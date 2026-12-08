"""tkinter 화면. 게임 규칙은 하나도 두지 않고 GameManager.scene()을 그리기만 한다.

창 전체가 Canvas 하나다. 장면이 바뀔 때마다 Canvas를 비우고
배경 → 인물 → 계급장 → 상태줄 → 대화창 → 버튼 순서로 다시 그린다.
"""

import random
import tkinter as tk

import data
from game import GameManager
from minigame_ui import open_view
from rank import draw_rank
import asset_manager
import dialogue
import sound
from uikit import (ImageButton, TEXT_DARK, TEXT_LIGHT, TEXT_OFF, TEXT_SUB,
                   background, branch_bg, bubble, draw, font, gauge, img, panel, title_tab)

WIDTH, HEIGHT = 1280, 720
# 인물 슬롯: 높이 600 고정, (x, y)는 발끝 가운데. 포즈마다 그림 너비가 달라도
# 발끝 기준이라 표정을 바꿔 끼워도 인물이 튀지 않는다
PLAYER_FOOT = (345, 700)       # 메인 화면 주인공
NPC_FOOT = (765, 700)          # 메인 화면 말하는 선임
MENU_FOOT = (200, 725)         # 타이틀, 군 선택 화면 주인공
ENDING_FOOT = (230, 720)
POP_X = 455                    # 스탯 변화 글자가 뜨는 x
DIALOG_X, DIALOG_Y = 20, 505   # 대화창 왼쪽 위
MENU_X = 1150                  # 오른쪽 행동 버튼 가운데 x

BRANCH_ICON = {"육군": "icon_army_s", "해병대": "icon_marine_s", "공군": "icon_airforce_s"}
STAT_COLOR = {"hp": "#c96a4a", "intel": "#5a86b8", "mental": "#7ba05b", "grudge": "#8e5aa8"}

# 보직 미니게임 배경. 공통 미니게임은 연병장
JOB_BG = {"보병": "range", "취사": "kitchen", "전산": "pc_room",
          "운전": "garage", "포병": "artillery", "정비": "hangar_inside"}

# 군별 고유 이벤트가 있던 날 아침 배경
BRANCH_EVENT_BG = {"혹한기 훈련": "winter", "유격 훈련": "ranger",
                   "천자봉 행군": "march_marine", "상륙 기습 훈련": "landing_marine",
                   "활주로 이물질 수거": "parade_airforce", "에어쇼 행사 지원": "airshow"}

# 일과 행동을 고른 뒤 인물 표정
ACTION_POSE = {"심부름": "sad", "PX": "px", "자기계발": "read", "체력단련": "determined",
               "후임 챙기기": "salute", "낮잠": "blank", "휴가 계획": "leave",
               "집합 걸기": "determined"}
EVENING_POSE = {"개인정비": "blank", "청소": "mop", "독서": "read"}

# 이벤트 문장에 들어 있는 낱말로 배경 고르기
EVENT_BG = [("PX", "px"), ("관물대", "barracks_day"), ("축구", "parade"),
            ("행보관", "office"), ("부사관", "office")]


# NPC 대사 문장 -> 행동 (갈굼이면 화난 얼굴을 고른다)
LINE_ACTION = dialogue.line_actions(data.NPCS)


def all_endings():
    names = [n for row in data.CAREERS.values() for n in row]
    names += [n for row in data.COMMON_CAREERS.values() for n in row]
    names += [n for n, _, _ in data.HIDDEN_ENDINGS] + ["부사관"] + list(data.RARE_ENDINGS)
    return names + [data.FAIL_ENDING]


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("재입대 줴줴이야")
        self.root.geometry(f"{WIDTH}x{HEIGHT}")
        self.root.resizable(False, False)
        self.canvas = tk.Canvas(root, width=WIDTH, height=HEIGHT, highlightthickness=0, bg="#000")
        self.canvas.pack()
        self.game = GameManager()
        self.last_choice = None   # 방금 고른 행동. 배경과 표정을 고를 때 쓴다
        self.log_mark = 0         # 선택 직전까지 쌓인 기록 줄 수
        self.prev_stats = None    # 직전 화면의 스탯. 바뀐 만큼 글자를 띄운다
        self._afters = []         # 이 화면에서 걸어 둔 root.after 번호
        self._promo_shown = None  # 진급 장면을 이미 보여 준 기록 위치
        self._call_shown = None   # 집합 장면을 이미 보여 준 기록 위치
        self._discharge_shown = False
        self.minigame_view = None
        self.music = sound.Music()
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.bind("<m>", lambda e: self.toggle_sound())  # 어디서든 M으로 소리 끄고 켜기
        self.show_title()

    # ------------------------------------------------------------ 소리
    def toggle_sound(self):
        if isinstance(self.root.focus_get(), tk.Entry):
            return  # 공문 타자 입력 중에는 M이 글자다
        muted = self.music.toggle()
        if hasattr(self, "sound_btn_label"):
            self.canvas.itemconfig(self.sound_btn_label, text="소리 켜기" if muted else "소리 끄기")

    def quit(self):
        self.music.stop()
        self.root.destroy()

    def after(self, ms, fn):
        """화면이 바뀔 때 한꺼번에 취소할 수 있게 after 번호를 모아 둔다."""
        self._afters.append(self.root.after(ms, fn))

    def clear(self):
        """화면 전환: 걸어 둔 타이머와 미니게임 키 입력을 모두 정리하고 캔버스를 비운다."""
        for i in self._afters:
            self.root.after_cancel(i)
        self._afters = []
        view = getattr(self, "minigame_view", None)
        if view is not None and view.running:
            view.stop()
        self.minigame_view = None
        self.canvas.config(cursor="")
        self.canvas.delete("all")

    def figure(self, key, foot, pose=None, rank=None):
        """인물 슬롯에 그림을 세운다. 발끝(foot) 기준, 높이 600 고정."""
        fx, fy = foot
        image = img(key)
        w = image.width() if not asset_manager.is_placeholder(key) else asset_manager.CHAR_SLOT[0]
        left, top = fx - w // 2, fy - asset_manager.CHAR_SLOT[1]
        draw(self.canvas, key, left, top, anchor="nw")
        # 계급장은 실제 그림의 빈칸 좌표에 맞춰 그리므로, 대체 그림에는 그리지 않는다
        if rank and not asset_manager.is_placeholder(key):
            draw_rank(self.canvas, left, top, pose, rank)

    def player_figure(self, foot, pose, rank):
        self.figure(f"chars/player_{pose}", foot, pose, rank)

    # ------------------------------------------------------------ 타이틀
    def show_title(self):
        self.clear()
        self.music.play("title")
        c = self.canvas
        if asset_manager.exists("bg/title"):
            # 타이틀 그림 안에 주인공이 이미 있다. 봉투 글자만 코드로 쓴다
            background(c, "title")
            c.create_text(486, 283, text="입영통지서", font=font(9), fill=TEXT_DARK)
        else:
            background(c, "gate_day")
            self.player_figure(MENU_FOOT, "salute", "이병")
        # 제목: 그림자 글자를 한 겹 깔아 배경 위에서도 잘 보이게
        for dx, dy, color in ((3, 3, "#3b3326"), (0, 0, "#f6d860")):
            c.create_text(860 + dx, 110 + dy, text="재입대 줴줴이야", font=font(48), fill=color)
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):  # 배경 위에서도 읽히게 흰 테두리
            c.create_text(860 + dx, 168 + dy, text="전역했는데 전산 오류로 다시 이병",
                          font=font(16), fill="#ffffff")
        c.create_text(860, 168, text="전역했는데 전산 오류로 다시 이병", font=font(16), fill=TEXT_DARK)
        panel(c, 600, 210, "menu")
        has_save = self.game.saver.load() is not None
        buttons = [("새 게임", self.show_branch_select, True),
                   ("이어하기", self.continue_game, has_save),
                   ("엔딩 도감", self.show_collection, True),
                   ("종료", self.confirm_quit, True)]
        for i, (text, cmd, ok) in enumerate(buttons):
            ImageButton(c, 860, 290 + i * 86, text, command=cmd, enabled=ok)
        b = ImageButton(c, 1170, 680, "소리 켜기" if self.music.muted else "소리 끄기",
                        tiny=True, size=12, command=self.toggle_sound)
        self.sound_btn_label = b.label

    def continue_game(self):
        if self.game.load_game():
            self._discharge_shown = False
            self.last_choice = None
            self.log_mark = self.game.log.total
            self.prev_stats = dict(self.game.player.stats)
            self.render()

    def confirm_quit(self):
        c = self.canvas
        c.create_rectangle(0, 0, WIDTH, HEIGHT, fill="#000", stipple="gray50", outline="")
        panel(c, 360, 230, "confirm")
        c.create_text(640, 290, text="게임을 종료하시겠습니까?", font=font(20), fill=TEXT_DARK)
        c.create_text(640, 325, text="진행 상황은 사이클마다 자동 저장됩니다.", font=font(13, False), fill=TEXT_SUB)
        ImageButton(c, 530, 410, "계속하기", command=self.show_title, small=True)
        ImageButton(c, 750, 410, "게임 종료", command=self.quit, small=True)
        bubble(c, 880, 215, "충성!")

    # ------------------------------------------------------------ 엔딩 도감
    def show_collection(self):
        self.clear()
        self.music.play("title")
        c = self.canvas
        background(c, "office")
        title_tab(c, "엔딩 도감", "icon_notebook_s")
        seen = self.game.saver.load_collection()
        names = all_endings()
        panel(c, 80, 110, "wide")
        c.create_text(640, 150, text=f"모은 엔딩 {sum(n in seen for n in names)} / {len(names)}",
                      font=font(18), fill=TEXT_DARK)
        cols, col_w, row_h = 4, 255, 37
        for i, name in enumerate(names):
            x = 150 + (i % cols) * col_w
            y = 200 + (i // cols) * row_h
            if name in seen:
                draw(c, "ui/icon_star_s", x, y)
                c.create_text(x + 24, y, text=name, font=font(14), fill=TEXT_DARK, anchor="w")
            else:
                c.create_text(x + 24, y, text="? ? ?", font=font(14), fill=TEXT_OFF, anchor="w")
        ImageButton(c, 190, 660, "타이틀로", command=self.show_title, small=True)

    # ------------------------------------------------------------ 군, 보직 선택
    def show_branch_select(self):
        self.clear()
        c = self.canvas
        background(c, "gate_day")
        title_tab(c, "출발 준비")
        self.player_figure(MENU_FOOT, "salute", "이병")
        panel(c, 700, 150, "menu", "어느 군으로 갈까?")
        for i, (branch, info) in enumerate(data.BRANCHES.items()):
            ImageButton(c, 960, 280 + i * 95, f"{branch} {info['months']}개월",
                        icon=BRANCH_ICON[branch],
                        command=lambda b=branch: self.show_job_select(b))
        bubble(c, 1150, 120, "충성!")
        ImageButton(c, 1110, 660, "타이틀로", command=self.show_title, small=True)

    def show_job_select(self, branch):
        self.clear()
        c = self.canvas
        background(c, "parade")
        title_tab(c, f"{branch} 보직 선택", BRANCH_ICON[branch])
        panel(c, 80, 110, "wide")
        for i, job in enumerate(data.jobs_for(branch)):
            y = 160 + i * 92
            tag = f"job{i}"
            draw(c, "ui/card_slot_s", 140, y, anchor="nw", tags=tag)
            bonus = ", ".join(f"{data.STAT_LABELS[k]} +{v}" for k, v in data.JOB_BONUS[job].items())
            c.create_text(250, y + 30, text=data.JOB_NAMES[job][branch], font=font(18),
                          fill=TEXT_DARK, anchor="w", tags=tag)
            c.create_text(250, y + 58, text=f"{bonus}   ·   미니게임 {', '.join(data.JOB_MINIGAMES[job])}",
                          font=font(12, False), fill=TEXT_SUB, anchor="w", tags=tag)
            draw(c, "ui/icon_star_s", 200, y + 42, tags=tag)
            c.tag_bind(tag, "<ButtonRelease-1>", lambda e, j=job: self.start(branch, j))
            c.tag_bind(tag, "<Enter>", lambda e: c.config(cursor="hand2"))
            c.tag_bind(tag, "<Leave>", lambda e: c.config(cursor=""))
        ImageButton(c, 190, 660, "군 다시 선택", command=self.show_branch_select, small=True)

    def start(self, branch, job):
        self.canvas.config(cursor="")
        self.game.new_game(branch, job)
        self._discharge_shown = False
        self.last_choice = None
        self.log_mark = self.game.log.total
        self.prev_stats = dict(self.game.player.stats)
        self.render()

    # ------------------------------------------------------------ 메인
    def pick_scene_art(self, scene):
        """지금 장면에 맞는 배경과 주인공 표정을 고른다."""
        state, text, st = scene["state"], scene["text"], scene["status"]
        stats, last = st["stats"], self.last_choice
        bg, pose = "barracks_day", "normal"
        if state == "morning":
            bg = "parade"
            _, npc_action = self.speaking_npc()
            if any("진급" in line for line in self.new_lines()):
                pose = "salute"
            elif "실수" in text or npc_action == "갈구기":
                pose = "awkward"   # 혼나는데 웃고 있지 않게
            elif npc_action == "심부름":
                pose = "sad"
            for line in self.new_lines():
                if line.startswith(("체력 100", "지능 100", "정신력 100", "찍힘도 0.")):
                    pose = "salute"   # 특급전사, 표창 같은 좋은 소식
                elif line.startswith(("눈앞이 하얘지더니", "더는 못 버티겠다", "찍힘도 100.")):
                    pose = "sad"
                for name, ev_bg in BRANCH_EVENT_BG.items():
                    if line.startswith(name):
                        bg = ev_bg
                        pose = "salute" if line.endswith("성공") else "sad"
        elif state == "day":
            bg = "barracks_day"
        elif state == "minigame":
            job = self.game.player.job
            common = scene["minigame"] in data.COMMON_MINIGAMES
            bg = "parade" if common else JOB_BG[job]
            if job == "보병" and st["branch"] == "해병대" and not common:
                bg = "beach_marine"
            pose = "determined"
        elif state == "event":
            bg = scene.get("event_bg") or next((b for word, b in EVENT_BG if word in text), "barracks_day")
            pose = "determined" if text.startswith("병장이 됐다") else "awkward"
        elif state == "evening":
            bg = "px" if last == "PX" else "barracks_day"
            pose = ACTION_POSE.get(last, "normal")
        elif state == "npc":
            bg = "barracks_night"
            if last == "청소" and asset_manager.exists("bg/cleaning"):
                bg = "cleaning"   # 청소 그림이 있으면 세면장 청소 장면으로
            pose = "sad" if "집합" in text else EVENING_POSE.get(last, "normal")
        # 스탯이 바닥이면 표정이 먼저 무너진다
        if state != "minigame" and pose not in ("salute",):
            if min(stats["hp"], stats["mental"]) <= 25:
                pose = "sad"
            elif stats["grudge"] >= 60 and pose == "normal":
                pose = "pout"
        return bg, pose

    def speaking_npc(self):
        """방금 생긴 기록 중 마지막으로 말하거나 움직인 선임과 그 행동. 없으면 (None, None)."""
        for line in reversed(self.new_lines()):
            for npc in data.NPCS:
                names = dialogue.all_names(npc["id"], npc["name"])  # 계급이 바뀐 이름까지
                if not any(line.startswith(n + ":") or line.startswith(n + "은") or
                           line.startswith(n + "이(가)") for n in names):
                    continue
                action = LINE_ACTION.get(line) or next(
                    (act for act, tpl in data.NPC_ACTION_LINES.items()
                     if tpl.format(name=npc["name"]) == line), None)
                return npc, action
        return None, None

    def scene_npc(self, scene):
        """이 장면에 세울 NPC와 그 행동. 말한 선임 > 이벤트에 나오는 사람 > 집합이면 김 병장."""
        npc, action = self.speaking_npc()
        if npc:
            return npc, action
        if scene["state"] == "event":
            npc_id = scene.get("event_npc")
            text = scene["text"]
            for n in data.NPCS:
                short = n["name"].split()[-1]  # '행보관', '병장' 같은 호칭만 나와도 찾는다
                in_text = any(name in text for name in dialogue.all_names(n["id"], n["name"]))
                if n["id"] == npc_id or in_text or (short == "행보관" and short in text):
                    return n, ("갈구기" if scene["text"].startswith("찍힘도 100") else None)
        if any("집합" in l and "면제권" not in l for l in self.new_lines()):
            return data.NPCS[0], "갈구기"
        return None, None

    def show_npc(self, npc, angry=False):
        """그림이 있는 NPC만 세운다. 화난 얼굴이 없으면 기본 얼굴로."""
        key = asset_manager.npc_key(npc["id"])
        if not asset_manager.exists(key):
            return  # 아직 그림이 없는 NPC는 이름표만
        if angry and asset_manager.exists(key + "_angry"):
            key += "_angry"
        self.figure(key, NPC_FOOT, pose=key.split("/")[1], rank=self.npc_rank(npc))

    def npc_rank(self, npc):
        """NPC 계급장: 주인공 계급에 맞춰 선임은 위, 동기는 같이, 후임은 아래. 간부는 없음."""
        return dialogue.npc_rank(npc["id"], self.game.player.rank)

    def npc_name(self, npc):
        return dialogue.display_name(npc["id"], npc["name"], self.game.player.rank)

    def new_lines(self):
        """방금 선택 뒤로 생긴 기록. 여러 줄짜리 기록(NPC 차례)은 한 줄씩 나눈다."""
        out = []
        for entry in self.game.log.since(self.log_mark):
            out.extend(entry.split("\n"))
        return out

    def render(self):
        scene = self.game.scene()
        # 집합이 걸린 날은 혼나는 장면을 먼저 보여 준다. 그 집합 때문에 게임이 끝나도 장면은 본다
        call = next((l for l in self.new_lines()
                     if "선임 집합" in l and "면제권" not in l), None)
        if call and self._call_shown != self.log_mark:
            self._call_shown = self.log_mark
            return self.show_call_scene("grudge" if call.startswith("찍힘도 100") else "normal",
                                        scene["status"]["rank"])
        if scene["state"] == "ending":
            return self.show_ending(scene)
        promo = [l for l in self.new_lines() if l.endswith("진급했다.")]
        if (scene["state"] == "morning" and promo
                and self._promo_shown != self.log_mark):
            self._promo_shown = self.log_mark
            rank = scene["status"]["rank"]
            return self.show_cutscene("event_promotion", [
                promo[-1], f"행보관이 가슴에 새 {rank} 계급장을 달아 주었다.",
                "생활관 사람들이 박수를 쳤다. 두 번째 군 생활인데도 눈물이 난다."], self.render)
        if scene["state"] == "minigame":
            self.clear()
            self.music.play("minigame")
            self.minigame_view = open_view(self, self.game.minigame, self.on_minigame)
            return
        self.clear()
        c = self.canvas
        st = scene["status"]
        bg, pose = self.pick_scene_art(scene)
        self.music.play("night" if scene["state"] in ("evening", "npc") else "day")
        background(c, branch_bg(bg, st["branch"]))
        self.player_figure(PLAYER_FOOT, pose, st["rank"])
        if scene["state"] == "npc" and self.last_choice == "청소":
            self.draw_bubbles()
        npc, action = self.scene_npc(scene)
        if npc:
            self.show_npc(npc, angry=action in ("갈구기", "심부름"))
            if not scene.get("memory"):  # '재입대 기억' 표시가 같은 자리에 올 때만 뺀다
                self.npc_name_tag(npc)
        self.draw_status(st)

        # 대화창: 방금 선택 뒤로 생긴 기록을 최대 5줄 보여 준다
        panel(c, DIALOG_X, DIALOG_Y, "dialog")
        lines = self.new_lines()[-4:] or [scene["text"]]  # 아래 한 줄은 가방 칸 자리
        c.create_text(DIALOG_X + 40, DIALOG_Y + 30, text="\n".join(lines), font=font(14, False),
                      fill=TEXT_DARK, anchor="nw", width=800)
        self.draw_bag(st["inventory"], scene["state"] in ("morning", "day", "evening"))

        options = scene["options"]
        if scene["state"] == "event":
            # 이벤트 선택지는 문장이 길어서 큰 버튼에 작은 글씨로
            if scene.get("memory"):
                c.create_rectangle(DIALOG_X + 30, DIALOG_Y - 34, DIALOG_X + 250, DIALOG_Y - 4,
                                   fill="#f6d860", outline="#3b3326")
                c.create_text(DIALOG_X + 140, DIALOG_Y - 19, text="재입대 기억이 떠오른다",
                              font=font(12), fill=TEXT_DARK)
            for i, (option_id, label) in enumerate(options):
                ImageButton(c, 1110, 200 + i * 86, label, size=13,
                            command=lambda o=option_id: self.on_choose(o))
        else:
            top = 110 if len(options) > 6 else 160
            gap = 62 if len(options) > 6 else 70
            for i, (option_id, label) in enumerate(options):
                ImageButton(c, MENU_X, top + i * gap, label, small=True,
                            command=lambda o=option_id: self.on_choose(o))

        self.draw_compass()
        self.show_changes(st["stats"])
        if any("집합" in line and "면제권" not in line for line in self.new_lines()):
            self.shake()

        if scene["state"] == "npc":
            c.create_text(MENU_X, 200, text="선임들이\n움직이는 중...", font=font(15),
                          fill=TEXT_LIGHT, justify="center")
            self.game.start_npc_turn()
            self.after(30, self.wait_npcs)

    def npc_name_tag(self, npc):
        """대화창 왼쪽 위 이름표와 호감도 하트 (호감도 20마다 하트 하나)"""
        c = self.canvas
        aff = next((n.affinity for n in self.game.npcs if n.id == npc["id"]), 50)
        x, y = DIALOG_X + 30, DIALOG_Y - 38
        c.create_rectangle(x, y, x + 260, y + 36, fill="#3b3326", outline="#7c7759", width=2)
        c.create_text(x + 14, y + 18, text=self.npc_name(npc), font=font(14), fill="#f6d860", anchor="w")
        hearts = round(aff / 20)
        c.create_text(x + 110, y + 18, text="♥" * hearts + "♡" * (5 - hearts), font=font(14),
                      fill="#e07a7a", anchor="w")

    def draw_bag(self, inventory, usable):
        """대화창 위 가방 6칸. 아이템을 누르면 쓴다."""
        c = self.canvas
        # 대화창 아래쪽 왼편. 진로 나침반과 나란히
        x0, y = DIALOG_X + 80, DIALOG_Y + 176
        c.create_text(x0 - 10, y, text="가방", font=font(11), fill=TEXT_SUB, anchor="e")
        for i in range(data.INVENTORY_SIZE):
            x = x0 + i * 48
            c.create_rectangle(x, y - 21, x + 44, y + 21, fill="#efe6cf", outline="#b5a888", width=1)
            if i >= len(inventory):
                continue
            name = inventory[i]
            tag = f"bag{i}"
            c.create_rectangle(x, y - 21, x + 44, y + 21, fill="", outline="", tags=tag)
            draw(c, f"minigame/item_{asset_manager.ITEM_ICON[name]}_s", x + 22, y, tags=tag)
            if usable:
                c.tag_bind(tag, "<ButtonRelease-1>", lambda e, i=i: self.use_item(i))
                c.tag_bind(tag, "<Enter>", lambda e, n=name: self.show_tip(n))
                c.tag_bind(tag, "<Leave>", lambda e: c.delete("tip"))

    def show_tip(self, name):
        c = self.canvas
        effect = data.ITEMS[name]
        if name in data.PASSIVE_ITEMS:
            desc = "집합이 걸리면 저절로 쓰임"
        else:
            desc = ", ".join(f"{data.STAT_LABELS[k]} {v:+d}" for k, v in effect.items()) + "  (클릭해서 사용)"
        x, y = DIALOG_X + 60, DIALOG_Y + 140  # 가방 바로 위, 대화창 안
        c.create_rectangle(x, y - 14, x + 310, y + 14, fill="#3b3326", outline="", tags="tip")
        c.create_text(x + 8, y, text=f"{name}: {desc}", font=font(11), fill=TEXT_LIGHT,
                      anchor="w", tags="tip")

    def use_item(self, index):
        self.log_mark = self.game.log.total
        if self.game.use_item(index):
            self.render()

    # ------------------------------------------------------------ 한 장짜리 장면
    def show_cutscene(self, key, lines, on_next, button="계속", music="fanfare"):
        """그림 한 장 + 대화창. 버튼을 누르면 on_next로 넘어간다. 그림이 없으면 바로 넘어간다."""
        if not asset_manager.exists(f"bg/{key}"):
            on_next()
            return
        self.clear()
        self.music.play(music)
        c = self.canvas
        background(c, key)
        panel(c, DIALOG_X, DIALOG_Y, "dialog")
        c.create_text(DIALOG_X + 40, DIALOG_Y + 34, text="\n".join(lines), font=font(16, False),
                      fill=TEXT_DARK, anchor="nw", width=800)
        ImageButton(c, DIALOG_X + 760, DIALOG_Y + 160, button, small=True, command=on_next)

    def show_call_scene(self, kind, rank, steps=None, i=0):
        """선임 집합: 밤 생활관에서 선임이 한 줄씩 혼낸다. 계속을 누르면 다음 줄."""
        self.music.play("night")
        if steps is None:
            steps = dialogue.call_scene(kind, self.game.rng, rank)
        if i >= len(steps):
            return self.render()
        self.clear()
        c = self.canvas
        npc_id, text = steps[i]
        npc = next(n for n in data.NPCS if n["id"] == npc_id)
        background(c, "barracks_night")
        self.player_figure(PLAYER_FOOT, "sad" if i < 2 else "pout", rank)
        self.show_npc(npc, angry=npc_id != "peer_lee")
        self.npc_name_tag(npc)
        panel(c, DIALOG_X, DIALOG_Y, "dialog")
        title = "찍힘도 100 집합" if kind == "grudge" else "선임 집합"
        c.create_text(DIALOG_X + 40, DIALOG_Y + 32, text=f"[{title}]", font=font(13), fill="#a33b2b",
                      anchor="nw")
        c.create_text(DIALOG_X + 40, DIALOG_Y + 64, text=f"{self.npc_name(npc)}: {text}", font=font(16, False),
                      fill=TEXT_DARK, anchor="nw", width=800)
        ImageButton(c, DIALOG_X + 760, DIALOG_Y + 160, "계속" if i < len(steps) - 1 else "해산",
                    small=True, command=lambda: self.show_call_scene(kind, rank, steps, i + 1))
        if i == 0:
            self.shake()

    # ------------------------------------------------------------ 반응 효과
    def draw_bubbles(self):
        """청소할 때 주인공 발밑에 비눗방울과 반짝임을 띄운다."""
        c = self.canvas
        rng = random.Random(self.game.cycle)  # 같은 화면에서는 같은 자리
        x0, y0 = PLAYER_FOOT[0], DIALOG_Y - 10   # 대화창에 가리지 않게 대화창 바로 위에
        for _ in range(14):
            x, y = x0 + rng.randint(-200, 120), y0 - rng.randint(0, 110)
            r = rng.randint(6, 16)
            c.create_oval(x - r, y - r, x + r, y + r, outline="#bfe3ff", width=2, tags="fx")
            c.create_oval(x - r // 3 - 2, y - r // 2 - 2, x - r // 3 + 2, y - r // 2 + 2,
                          fill="#ffffff", outline="", tags="fx")
        for _ in range(5):
            x, y = x0 + rng.randint(-220, 200), y0 - rng.randint(20, 300)
            s = rng.randint(6, 11)  # 글꼴에 따라 기호가 깨지지 않게 반짝임은 직접 그린다
            c.create_polygon(x, y - s, x + s / 3, y - s / 3, x + s, y, x + s / 3, y + s / 3,
                             x, y + s, x - s / 3, y + s / 3, x - s, y, x - s / 3, y - s / 3,
                             fill="#fff6b0", outline="", tags="fx")


    def draw_compass(self):
        """대화창 오른쪽 아래: 지금 전역하면 갈 진로"""
        name, hint = self.game.career_preview()
        c = self.canvas
        x, y = DIALOG_X + 860, DIALOG_Y + 172
        color = "#a33b2b" if name == data.FAIL_ENDING else TEXT_DARK
        draw(c, "ui/icon_compass_s", x - 250, y)
        c.create_text(x - 222, y - 9, text=f"진로 나침반  {name}", font=font(11), fill=color, anchor="w")
        c.create_text(x - 222, y + 9, text=hint, font=font(10, False), fill=TEXT_SUB, anchor="w")

    def show_changes(self, stats):
        """스탯이 바뀐 만큼 인물 옆에 '+5 체력' 같은 글자를 띄웠다가 지운다."""
        prev, self.prev_stats = self.prev_stats, dict(stats)
        if not prev:
            return
        changes = [(k, stats[k] - prev[k]) for k in data.STATS if stats[k] != prev[k]]
        for i, (k, d) in enumerate(changes):
            good = d > 0 if k != "grudge" else d < 0
            color = "#3f7a3a" if good else "#a33b2b"
            text = f"{data.STAT_LABELS[k]} {d:+d}"
            x, y = POP_X, 150 + i * 44
            self.pop_seq = getattr(self, "pop_seq", 0) + 1
            tag = f"pop{self.pop_seq}"
            # 글자 뒤에 흰 테두리를 깔아 어떤 배경에서도 읽히게
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                self.canvas.create_text(x + dx, y + dy, text=text, font=font(22), fill="#ffffff",
                                        anchor="w", tags=tag)
            self.canvas.create_text(x, y, text=text, font=font(22), fill=color, anchor="w", tags=tag)
            self._float(tag, 0)

    def _float(self, tag, step):
        if step >= 30:
            self.canvas.delete(tag)
            return
        self.canvas.move(tag, 0, -1)
        self.after(40, lambda: self._float(tag, step + 1))

    def shake(self, step=0):
        offsets = [10, -18, 14, -10, 6, -2]
        if step < len(offsets):
            self.canvas.move("all", offsets[step], 0)
            self.after(40, lambda: self.shake(step + 1))

    def draw_status(self, st):
        c = self.canvas
        c.create_rectangle(0, 0, WIDTH, 58, fill="#3b3326", outline="")
        c.create_rectangle(0, 58, WIDTH, 61, fill="#7c7759", outline="")
        draw(c, f"ui/{BRANCH_ICON[st['branch']]}", 28, 29)
        c.create_text(58, 19, text=f"{st['branch']} {st['rank']}", font=font(15), fill="#f6d860", anchor="w")
        c.create_text(58, 42, text=f"{st['job']} · {st['cycle']}사이클", font=font(11, False),
                      fill=TEXT_LIGHT, anchor="w")
        x = 230
        for key in data.STATS:
            gauge(c, x, 29, data.STAT_LABELS[key], st["stats"][key], STAT_COLOR[key], width=100)
            x += 205
        # 진행률
        c.create_text(1060, 19, text=f"복무 진행 {st['progress']:.1f}%", font=font(11),
                      fill=TEXT_LIGHT, anchor="w")
        c.create_rectangle(1060, 34, 1260, 46, fill="#2a251c", outline="#8a7d62")
        c.create_rectangle(1061, 35, 1061 + 198 * st["progress"] / 100, 45, fill="#f6d860", outline="")

    def on_choose(self, option_id):
        self.last_choice = option_id
        self.log_mark = self.game.log.total
        self.game.choose(option_id)
        self.render()

    def wait_npcs(self):
        # 화면은 메인 스레드에서만 바꾼다. NPC 결과는 queue로 받아 after()로 확인
        if self.game.poll_npc_turn():
            self.render()
        else:
            self.after(30, self.wait_npcs)

    def on_minigame(self, grade):
        self.log_mark = self.game.log.total
        self.game.finish_minigame(grade)
        self.render()

    def show_ending(self, scene):
        failed = scene["ending"] == data.FAIL_ENDING
        if not failed and not self._discharge_shown:
            self._discharge_shown = True
            return self.show_cutscene("event_discharge", [
                "전역 날 아침. 더플백을 메고 정문을 나섰다.",
                "뒤에서 생활관 사람들이 손을 흔든다. 이번엔 진짜 마지막 경례다.",
                "충성!"], lambda: self.show_ending(scene), button="전역하기")
        self.clear()
        self.music.play("night" if failed else "fanfare")
        c = self.canvas
        background(c, "notice" if failed else "gate_sunset")
        if not failed:
            self.player_figure(ENDING_FOOT, "leave", "병장")
        panel(c, 620, 170, "menu")
        c.create_text(880, 225, text="입영통지서가 도착했다" if failed else "전역을 축하합니다",
                      font=font(16, False), fill=TEXT_SUB)
        c.create_text(880, 275, text=scene["ending"], font=font(30), fill=TEXT_DARK)
        # 마지막 기록 대신 이번 판 요약: 군, 보직, 복무 기간, 최종 스탯
        p = self.game.player
        stat_line = "   ".join(f"{data.STAT_LABELS[k]} {p.stats[k]}" for k in ("hp", "intel", "mental"))
        cause = next((l for l in reversed(self.game.log) if l in ("탈영", "의병전역", "다른 부대 전입")), None)
        recent = [f"{p.branch} {data.JOB_NAMES[p.job][p.branch]} · {self.game.cycle}사이클",
                  stat_line, f"찍힘도 {p.stats['grudge']}"]
        if failed:
            recent.insert(0, {"탈영": "정신력이 바닥나 탈영했다.",
                              "의병전역": "체력이 바닥나 의병전역했다.",
                              "다른 부대 전입": "찍힘도 100 집합 세 번 끝에 다른 부대로 전입됐다."
                              }.get(cause, "전역 기준 지능 70에 못 미쳤다."))
        c.create_text(880, 380, text="\n".join(recent), font=font(12, False), fill=TEXT_SUB,
                      justify="center", width=440)
        ImageButton(c, 770, 530, "엔딩 도감", command=self.show_collection, small=True)
        ImageButton(c, 990, 530, "타이틀로", command=self.show_title, small=True)
        bubble(c, 1150, 130, "다시?" if failed else "충성!")
