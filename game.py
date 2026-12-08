"""GameManager: 사이클 진행, 진급, 해금, 실패와 엔딩 판정.

이 파일은 tkinter를 전혀 모른다. 화면 없이도 돌아가야
tests/simulate.py로 자동 플레이 밸런스 테스트를 할 수 있다.

UI와의 약속
  UI -> 로직 : new_game(), load_game(), choose(option_id), finish_minigame(grade),
               start_npc_turn(), poll_npc_turn()
  로직 -> UI : scene()  지금 보여 줄 장면 하나를 dict로 돌려준다
"""

import collections
import copy
import queue
import random
import threading

import data
import dialogue
import events
import items
import minigames
from characters import Player, make_npcs
from storage import SaveManager

NPC_TIMEOUT = 1.0  # 초. 늦은 NPC는 '대기'로 처리


class GameLog(collections.deque):
    """최근 기록 200줄. total은 지금까지 쌓인 전체 줄 수라서
    UI가 '방금 선택 뒤로 새로 생긴 줄'만 골라 보여 줄 수 있다."""

    def __init__(self):
        super().__init__(maxlen=200)
        self.total = 0

    def append(self, line):
        super().append(line)
        self.total += 1

    def since(self, total_before):
        n = min(self.total - total_before, len(self))
        return list(self)[len(self) - n:] if n > 0 else []


class GameManager:
    def __init__(self, seed=None, save_manager=None, autosave=True):
        self.rng = random.Random(seed)
        self.saver = save_manager or SaveManager()
        self.autosave = autosave
        self.events = events.EventManager(self.rng)
        self.player = None
        self.npcs = []
        self.state = "title"
        self.cycle = 0
        self.log = GameLog()
        self.pending_event = None
        self.minigame = None
        self.message = ""
        self.ending = None
        self.done_branch_events = []
        self.nco_offered = False
        self.seen_events = set()
        self._reset_run_flags()
        self.result_queue = queue.Queue()
        self._threads = []

    # ------------------------------------------------------------ 시작
    def new_game(self, branch, job):
        if job not in data.jobs_for(branch):
            raise ValueError(f"{branch}에는 {job} 보직이 없다")
        self.player = Player(branch, job)
        self.npcs = make_npcs()
        self.cycle = 1
        self.log.clear()
        # 한 판 끝나고 타이틀에서 새로 시작할 때 이전 판 기록이 남지 않게
        self.pending_event = None
        self.minigame = None
        self.ending = None
        self.done_branch_events = []
        self.nco_offered = False
        self.seen_events = set()
        self._reset_run_flags()
        self._start_morning()

    def _reset_run_flags(self):
        """한 판 안에서만 기억하는 값들. 새 게임마다 처음으로 돌린다."""
        self.grudge_calls = 0        # 찍힘도 100 집합을 당한 횟수 (면담에서 반성문을 쓰면 0으로)
        self.grudge_calls_total = 0  # 이번 판 전체 횟수. 4번째면 선택지 없이 전입
        self.grudge_warned = False   # 찍힘도 80 경고를 이미 했는지
        self.grudge_peak = 0         # 이번 판 찍힘도 최고치 (표창 조건)
        self.milestones = set()      # 이미 본 스탯 0, 100 이벤트
        self.zen_cycles = 0          # 정신력 100 '해탈': 남은 동안 갈굼이 안 통한다
        self.last_lines = {}         # NPC별 마지막 대사. 같은 말을 연달아 하지 않게
        self.recent_minigames = []   # 최근에 한 미니게임. 같은 게임이 연달아 나오지 않게
        self.last_call_cycle = -99   # 마지막으로 집합을 당한 사이클. 며칠은 쉬게 한다
        self.today_actions = set()   # 오늘 고른 일과와 저녁 행동. 상황 대사에 쓴다
        self.today_grade = None      # 오늘 훈련 결과
        self.said_situations = set() # 이번 판에 이미 나온 상황 대사
        self.promoted_cycle = -99    # 마지막으로 진급한 사이클
        self.idle_days = 0           # 공부(지능이 오르는 일)를 안 한 날이 며칠째인지
        self.intel_mark = None       # 하루를 시작할 때 지능

    def load_game(self):
        state = self.saver.load()
        if not state:
            return False
        self.player = Player.from_dict(state["player"])
        self.npcs = make_npcs()
        for npc in self.npcs:
            npc.affinity = state["affinity"].get(npc.id, 50)
        self.cycle = state["cycle"]
        self.done_branch_events = state["done_branch_events"]
        self.nco_offered = state["nco_offered"]
        self.seen_events = set(state.get("seen_events", []))
        self._reset_run_flags()
        self.grudge_calls = state.get("grudge_calls", 0)
        self.grudge_calls_total = state.get("grudge_calls_total", self.grudge_calls)
        self.grudge_peak = state.get("grudge_peak", 0)
        self.milestones = set(state.get("milestones", []))
        self.last_call_cycle = state.get("last_call_cycle", -99)
        self._start_morning()
        return True

    def to_dict(self):
        return {
            "player": self.player.to_dict(),
            "affinity": {n.id: n.affinity for n in self.npcs},
            "cycle": self.cycle,
            "done_branch_events": self.done_branch_events,
            "nco_offered": self.nco_offered,
            "seen_events": sorted(self.seen_events),
            "grudge_calls": self.grudge_calls,
            "grudge_calls_total": self.grudge_calls_total,
            "grudge_peak": self.grudge_peak,
            "milestones": sorted(self.milestones),
            "last_call_cycle": self.last_call_cycle,
        }

    @property
    def total_cycles(self):
        return data.BRANCHES[self.player.branch]["cycles"]

    # ------------------------------------------------------------ 장면
    def scene(self):
        p = self.player
        status = None
        if p:
            status = {"branch": p.branch, "job": data.JOB_NAMES[p.job][p.branch],
                      "rank": p.rank, "stats": dict(p.stats),
                      "progress": round(p.progress * 100, 1), "cycle": self.cycle,
                      "inventory": list(p.inventory)}
        options = []
        if self.state == "morning":
            options = [("next", "일과 시작")]
        elif self.state == "day":
            options = [(a, a) for a in p.available_actions()]
        elif self.state == "event":
            options = [(str(i), dialogue.npcize(opt[0], p.rank))
                       for i, opt in enumerate(self.pending_event["options"])]
        elif self.state == "evening":
            options = [("개인정비", "개인정비"), ("청소", "청소"), ("독서", "독서")]
        elif self.state == "minigame":
            options = []  # UI가 미니게임 화면을 띄우고 finish_minigame()을 부른다
        return {"state": self.state, "text": self.message, "options": options,
                "status": status, "minigame": self.minigame.name if self.minigame else None,
                "ending": self.ending,
                "event_bg": self.pending_event.get("bg") if self.pending_event else None,
                "memory": bool(self.pending_event and self.pending_event.get("memory")),
                "event_npc": self.pending_event.get("npc") if self.pending_event else None}

    def _say(self, text):
        self.message = text
        self.log.append(text)

    # ------------------------------------------------------------ 입력
    def choose(self, option_id):
        handler = {"morning": self._after_morning, "day": self._do_action,
                   "event": self._do_event, "evening": self._do_evening}.get(self.state)
        if handler is None:
            raise RuntimeError(f"{self.state} 상태에서는 선택할 수 없다")
        handler(option_id)

    def finish_minigame(self, grade):
        p = self.player
        p.change_stat(p.main_stat, data.MINIGAME_REWARD[grade])
        if grade == "하":
            p.change_stat("grudge", data.MINIGAME_FAIL_GRUDGE)
        p.apply(data.DELTAS["훈련"])
        p.train_count += 1
        self.today_grade = grade
        self._say(f"{self.minigame.name} 결과: {grade}")
        npc_id, text = self.rng.choice(dialogue.TRAINING_COMMENTS[grade])
        base = next(n.name for n in self.npcs if n.id == npc_id)
        name = dialogue.display_name(npc_id, base, self.player.rank)
        self.log.append(dialogue.format_line(name, text))
        self.minigame = None
        self._after_day()

    # ------------------------------------------------------------ 아침
    def _start_morning(self):
        self.state = "morning"
        self.today_actions = set()
        self.today_grade = None
        p = self.player
        p.apply(data.DELTAS["아침"])
        kind = self.rng.choice(["실내점호", "실외점호와 뜀걸음"])
        text = f"{self.cycle}사이클 아침. {kind}."
        # 어제 지능이 안 올랐으면 공부 안 한 날로 센다. 며칠 이어지면 머리가 굳는다
        if self.intel_mark is not None:
            self.idle_days = 0 if p.stats["intel"] > self.intel_mark else self.idle_days + 1
        if self.idle_days >= data.INTEL_IDLE_DAYS:
            p.change_stat("intel", -data.INTEL_DECAY)
            text += f" 책을 놓은 지 {self.idle_days}일째, 머리가 굳는 느낌이다."
        self.intel_mark = p.stats["intel"]
        if self.rng.random() < data.MORNING_MISTAKE_RATE:
            p.apply(data.DELTAS["점호 실수"])
            text += " 점호 중에 실수를 했다. 찍힘도가 올랐다."
        self._say(text)

    def _after_morning(self, _):
        if not self._check_fail():
            self.state = "day"
            self._say("오늘 일과는 무엇을 할까?")

    # ------------------------------------------------------------ 일과
    def _do_action(self, action):
        p = self.player
        if action not in p.available_actions():
            raise ValueError(f"아직 고를 수 없는 행동: {action}")
        if action == "훈련":
            name = minigames.pick(p.job, self.rng, self.recent_minigames)
            self.recent_minigames = (self.recent_minigames + [name])[-4:]  # 최근 4개는 피한다
            self.minigame = minigames.create(name, p.rank)
            self.state = "minigame"
            self._say(f"훈련: {name}")
            return
        p.train_count = 0
        self.today_actions.add(action)
        p.apply(data.DELTAS[action])
        text = f"{action}을(를) 했다."
        if action == "PX":
            text += " " + " ".join(items.visit_px(p, self.rng))
        if action == "집합 걸기":
            # 바로 끝내지 않고, 무슨 말을 할지 고르는 장면으로
            self.pending_event = data.PLAYER_CALL
            self.state = "event"
            self._say(data.PLAYER_CALL["text"])
            return
        self._say(text)
        self._after_day()

    def _after_day(self):
        if self._check_fail():
            return
        p = self.player
        if p.rank == "상병" and not self.nco_offered and self.rng.random() < 0.2:
            self.nco_offered = True
            self.pending_event = {"id": "nco", "text": "행보관이 부사관 지원을 권한다.",
                                  "options": [("수락한다", {}), ("정중히 거절한다", {})]}
            self.state = "event"
            self._say(self.pending_event["text"])
            return
        if self.rng.random() < data.EVENT_RATE:
            ev = self.events.pick_event(p.rank, self.seen_events, p.branch)
            if ev:
                self.seen_events.add(ev["id"])
                self.pending_event = ev
                self.state = "event"
                self._say(dialogue.npcize(ev["text"], p.rank))
                return
        self._start_evening()

    def _do_event(self, option_id):
        ev = self.pending_event
        idx = int(option_id)
        if ev["id"] == "nco":
            self.player.accepted_nco = idx == 0
            self._say("부사관 지원서를 냈다." if idx == 0 else "아직은 전역이 좋다.")
        elif ev["id"] == "jung_meeting":
            self._do_jung_meeting(idx)
            return
        elif ev["id"] == "jung_final":
            self.pending_event = None
            self._say(ev["options"][0][2])
            self.log.append("다른 부대 전입")
            self._finish(data.FAIL_ENDING)
            return
        elif ev["id"] == "player_call":
            self._do_player_call(idx)
            return
        else:
            label, _ = self.events.resolve(self.player, ev, idx)
            self._say(dialogue.npcize(label, self.player.rank))
        self.pending_event = None
        if not self._check_fail():
            self._start_evening()

    # ------------------------------------------------------------ 저녁
    def _start_evening(self):
        self.state = "evening"
        self._say("저녁 시간이다.")

    def _do_evening(self, option_id):
        p = self.player
        self.today_actions.add(option_id)
        p.apply(data.DELTAS[option_id])
        if p.stats["grudge"] >= data.STAT_MAX:
            self._grudge_call()
            return
        scale = data.BRANCHES[p.branch].get("call_scale", 1.0)
        rested = self.cycle - self.last_call_cycle > data.CALL_COOLDOWN  # 집합 뒤 며칠은 안 걸린다
        if rested and self.rng.random() < events.call_probability(p.rank, p.stats["grudge"]) * scale:
            self.last_call_cycle = self.cycle
            if "집합 면제권" in p.inventory:
                p.inventory.remove("집합 면제권")
                self._say("집합이 걸렸지만 면제권을 썼다.")
            else:
                p.apply(data.DELTAS["집합 당함"])
                self._say("저녁 점호 후 선임 집합. 정신력이 깎였다.")
        else:
            self._say(f"{option_id}로 하루를 마쳤다.")
        if self._check_fail():
            return
        self.state = "npc"  # UI는 start_npc_turn() 후 poll_npc_turn()을 after()로 반복

    # ------------------------------------------------------------ 찍힘도 100
    def _grudge_call(self):
        """일과가 끝났는데 찍힘도가 100이면 확률과 상관없이 선임 집합. 면제권도 안 통한다."""
        p = self.player
        self.grudge_calls += 1
        self.grudge_calls_total += 1
        self.last_call_cycle = self.cycle
        p.change_stat("mental", data.GRUDGE_CALL_MENTAL)
        p.stats["grudge"] = data.GRUDGE_CALL_AFTER
        self.grudge_warned = False
        self._say(f"찍힘도 100. 저녁 점호가 끝나자 선임 집합이 걸렸다. 생활관 전원이 나 때문에 불려 나왔다. "
                  f"(누적 {self.grudge_calls_total}/{data.GRUDGE_CALLS_FINAL}: "
                  f"{data.GRUDGE_CALLS_LIMIT}번째면 행보관 면담, {data.GRUDGE_CALLS_FINAL}번째면 전입)")
        if self._check_fail():
            return
        if self.grudge_calls_total >= data.GRUDGE_CALLS_FINAL:
            self.pending_event = data.JUNG_FINAL
            self.state = "event"
            self._say(data.JUNG_FINAL["text"])
            return
        if self.grudge_calls >= data.GRUDGE_CALLS_LIMIT:
            self.pending_event = data.JUNG_MEETING
            self.state = "event"
            self._say(data.JUNG_MEETING["text"])
            return
        self.state = "npc"

    def _do_jung_meeting(self, idx):
        p = self.player
        label, changes, result = data.JUNG_MEETING["options"][idx]
        self.pending_event = None
        if idx == 1:  # 다른 부대 전입: 게임 실패
            self._say(result)
            self.log.append("다른 부대 전입")
            self._finish(data.FAIL_ENDING)
            return
        p.apply(changes)
        # 반성문이면 처음부터, 버티면 바로 다음 100에 다시 불려 온다
        self.grudge_calls = 0 if idx == 0 else data.GRUDGE_CALLS_LIMIT - 1
        self._say(result)
        if not self._check_fail():
            self.state = "npc"

    def _do_player_call(self, idx):
        p = self.player
        ev = data.PLAYER_CALL
        label, changes, result, affinity = ev["options"][idx]
        self.pending_event = None
        p.apply(changes)
        for npc in self.npcs:
            if npc.rank == "후임":
                npc.affinity = max(0, min(100, npc.affinity + affinity))
        self._say(result)
        if idx == 1 and self.rng.random() < ev["report_rate"]:
            p.change_stat("grudge", ev["report_grudge"])
            self.log.append(ev["report_text"])
        if not self._check_fail():
            self._start_evening()

    def _grudge_watch(self):
        """사이클이 끝날 때 찍힘도 경고. 80을 넘으면 한 번 알려 준다."""
        p = self.player
        g = p.stats["grudge"]
        self.grudge_peak = max(self.grudge_peak, g)
        if g >= data.GRUDGE_WARN and not self.grudge_warned:
            self.grudge_warned = True
            self.log.append(f"찍힘도 {g}. 요즘 선임들 눈빛이 심상치 않다. 100이 되면 집합이다.")
        elif g < 60:
            self.grudge_warned = False

    # ------------------------------------------------------------ NPC 병렬 처리
    def start_npc_turn(self):
        ctx = {"player_rank": self.player.rank, "stats": dict(self.player.stats)}
        self.result_queue = queue.Queue()
        self._threads = []
        for npc in self.npcs:
            seed = self.rng.random()
            npc_copy = copy.deepcopy(npc)  # 스레드는 복사본만 읽는다
            t = threading.Thread(target=self._npc_worker, args=(npc_copy, ctx, seed), daemon=True)
            t.start()
            self._threads.append(t)

    def _npc_worker(self, npc, ctx, seed):
        self.result_queue.put((npc.id, npc.decide(ctx, seed)))

    def situation_ctx(self):
        """상황 대사(dialogue.SITUATIONS)가 조건을 볼 때 쓰는 지금 상태."""
        p = self.player
        return {**p.stats, "rank": p.rank, "cycle": self.cycle, "progress": p.progress * 100,
                "branch": p.branch, "job": p.job, "inventory": list(p.inventory),
                "actions": set(self.today_actions), "grade": self.today_grade,
                "promoted_recent": self.cycle - self.promoted_cycle <= 1,
                "after_call": self.cycle - self.last_call_cycle == 1}

    def poll_npc_turn(self, block=False):
        """결과가 다 모였으면 반영하고 True. block=True면 기다린다(테스트용)."""
        if block:
            for t in self._threads:
                t.join(NPC_TIMEOUT)
        elif any(t.is_alive() for t in self._threads):
            return False
        results = {}
        while not self.result_queue.empty():
            npc_id, action = self.result_queue.get()
            results[npc_id] = action
        lines = []
        ctx = self.situation_ctx()
        for npc in self.npcs:  # 출력 순서를 NPC 순서로 고정해 재현 가능하게
            action = results.get(npc.id, "무시")
            name = dialogue.display_name(npc.id, npc.name, self.player.rank)  # '박 상병'처럼 지금 계급으로
            if action == "갈구기" and self.zen_cycles:
                lines.append(f"{name}이(가) 갈궜지만 아무렇지 않다. 해탈의 경지다.")
                continue
            self.player.apply(data.NPC_ACTION_EFFECTS[action])
            npc.affinity = max(0, min(100, npc.affinity + (2 if action in ("챙겨주기", "대화") else -1)))
            line = None
            if action != "심부름" and self.rng.random() < dialogue.SITUATION_RATE:
                line, _ = dialogue.situation_line(npc.id, name, ctx, self.rng)
                if line in self.said_situations:  # 한 판에서 같은 상황 대사는 되도록 한 번만
                    line = None
            if line:
                self.said_situations.add(line)
            else:
                line = dialogue.pick_line(npc.id, name, action, self.player.rank, npc.affinity,
                                          self.rng, self.last_lines.get(npc.id, []))
            line = line or data.NPC_ACTION_LINES[action].format(name=name)
            self.last_lines[npc.id] = (self.last_lines.get(npc.id, []) + [line])[-4:]  # 최근 4마디는 피한다
            lines.append(line)
        self._say("\n".join(lines))
        self._end_cycle()
        return True

    # ------------------------------------------------------------ 사이클 끝
    def _end_cycle(self):
        if self._check_fail():
            return
        p = self.player
        self._grudge_watch()
        self._stat_milestones()
        if self.zen_cycles:
            self.zen_cycles -= 1
        p.progress = min(1.0, p.progress + 1 / self.total_cycles)
        if p.update_rank():
            self.promoted_cycle = self.cycle
            self.log.append(f"{p.rank}(으)로 진급했다.")
        for ev in data.BRANCH_EVENTS[p.branch]:
            if ev["name"] not in self.done_branch_events and ev["rank"] == p.rank:
                self.done_branch_events.append(ev["name"])
                ok, leave = self.events.resolve_branch_event(p, ev)
                self.log.append(f"{ev['name']} {'성공' if ok else '실패'}")
                self.log.append(ev.get("win_text" if ok else "lose_text", ""))
                if leave:
                    p.progress = min(1.0, p.progress + leave / self.total_cycles)
                    p.update_rank()
        if p.progress >= 1.0 - 1e-9:
            self._finish(self.judge_ending())
            return
        self.cycle += 1
        if self.autosave:
            self.saver.save(self.to_dict())
        self._start_morning()

    def _check_fail(self):
        """체력이나 정신력이 0이면 첫 번째는 구제하고, 두 번째면 실패."""
        p = self.player
        for stat, rescue_key, fail_cause in (("hp", "hp0", "의병전역"), ("mental", "mental0", "탈영")):
            if p.stats[stat] > 0:
                continue
            if rescue_key not in self.milestones:
                self.milestones.add(rescue_key)
                ev = data.STAT_EVENTS[rescue_key]
                p.stats[stat] = ev["restore"]
                p.apply(ev.get("changes", {}))
                self.log.append(ev["text"])
                continue
            self.log.append(fail_cause)
            self._finish(data.FAIL_ENDING)
            return True
        return False

    def _stat_milestones(self):
        """스탯이 100(또는 찍힘도 0)에 닿으면 판당 한 번 이벤트."""
        p = self.player
        s = p.stats
        checks = {
            "hp100": s["hp"] >= data.STAT_MAX,
            "intel100": s["intel"] >= data.STAT_MAX,
            "mental100": s["mental"] >= data.STAT_MAX,
            "intel0": s["intel"] <= data.STAT_MIN,
            # 한 번이라도 30 넘게 찍혔다가 0까지 씻어 냈을 때만 표창
            "grudge0": s["grudge"] <= data.STAT_MIN and self.grudge_peak >= 30,
        }
        for key, hit in checks.items():
            if not hit or key in self.milestones:
                continue
            self.milestones.add(key)
            ev = data.STAT_EVENTS[key]
            p.apply(ev.get("changes", {}))
            self.log.append(ev["text"])
            if ev.get("leave"):
                p.progress = min(1.0, p.progress + ev["leave"] / self.total_cycles)
            if ev.get("hidden_bonus"):
                p.hidden_bonus += ev["hidden_bonus"]
            if ev.get("item") and len(p.inventory) < data.INVENTORY_SIZE:
                p.inventory.append(ev["item"])
            if ev.get("affinity"):
                for npc in self.npcs:
                    npc.affinity = max(0, min(100, npc.affinity + ev["affinity"]))
            if key == "mental100":
                self.zen_cycles = 2

    def _finish(self, ending):
        self.ending = ending
        self.state = "ending"
        self._say(f"엔딩: {ending}")
        if self.autosave:
            self.saver.save_collection(ending)
            self.saver.delete_save()

    # ------------------------------------------------------------ 엔딩 판정
    def judge_ending(self):
        p, s, r = self.player, self.player.stats, self.rng
        for name in data.RARE_ENDINGS:
            if r.random() < data.RARE_RATE:
                return name
        if s["intel"] < data.DISCHARGE_INTEL:
            return data.FAIL_ENDING
        if p.accepted_nco and s["hp"] >= 70:
            return "부사관"
        conditions = {
            "pilot": p.branch == "공군" and s["intel"] >= 85 and s["hp"] >= 80,
            "captain": p.branch == "해병대" and s["hp"] >= 85 and s["mental"] >= 80,
            "fishing": s["hp"] >= 80 and s["mental"] >= 75 and 70 <= s["intel"] <= 74,
            "dao": s["mental"] >= 95 and 70 <= s["intel"] <= 79,
            "rest": all(70 <= s[k] <= 79 for k in ("hp", "intel", "mental")),
        }
        for name, key, chance in data.HIDDEN_ENDINGS:
            bonus = p.hidden_bonus if key in ("pilot", "captain") else 0
            if conditions[key] and r.random() < chance + bonus:
                return name
        return self.career()

    def use_item(self, index):
        """가방의 아이템을 쓴다. 아침, 일과, 저녁에만 쓸 수 있다. 바뀐 문장을 돌려준다."""
        p = self.player
        if self.state not in ("morning", "day", "evening") or not 0 <= index < len(p.inventory):
            return None
        name = p.inventory[index]
        if name in data.PASSIVE_ITEMS:
            text = f"{name}은(는) 집합이 걸리면 저절로 쓰인다."
        else:
            items.use_item(p, index)
            effect = ", ".join(f"{data.STAT_LABELS[k]} {v:+d}" for k, v in data.ITEMS[name].items())
            text = f"{name}을(를) 썼다. {effect}"
        self.log.append(text)
        return text

    def career_preview(self):
        """화면의 '진로 나침반'용. 지금 전역하면 어디로 가는지 (이름, 한 줄 힌트)로 돌려준다.
        희귀, 히든 엔딩은 운이 섞여서 여기서는 보여 주지 않는다."""
        p = self.player
        s = p.stats
        if s["intel"] < data.DISCHARGE_INTEL:
            return "입영통지서", f"지능 {data.DISCHARGE_INTEL - s['intel']} 부족"
        if p.accepted_nco and s["hp"] < 70:
            return "부사관 지원 중", f"체력 {70 - s['hp']} 부족"
        if p.accepted_nco:
            return "부사관", "지원서 제출 완료"
        order = ["intel", "hp", "mental"]
        best = max(order, key=lambda k: (s[k], -order.index(k)))
        target = data.CAREERS[p.job][order.index(best)]
        if s[best] >= data.CAREER_THRESHOLD:
            return target, "보직 진로 달성"
        need = data.CAREER_THRESHOLD - s[best]
        return f"{data.STAT_LABELS[best]} 계열 일반 직업", f"{data.STAT_LABELS[best]} {need} 더 올리면 {target}"

    def career(self):
        p = self.player
        order = ["intel", "hp", "mental"]  # 같으면 지능, 체력, 정신력 순
        best = max(order, key=lambda k: (p.stats[k], -order.index(k)))
        if p.stats[best] >= data.CAREER_THRESHOLD:
            return data.CAREERS[p.job][order.index(best)]
        return self.rng.choice(data.COMMON_CAREERS[best])
