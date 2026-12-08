"""계획서 3.5절 테스트 설계 중 로직으로 확인할 수 있는 항목.

    python -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import data  # noqa: E402
import events  # noqa: E402
import items  # noqa: E402
from characters import Player  # noqa: E402
from game import GameManager  # noqa: E402
from storage import SaveManager  # noqa: E402


def new_game(branch="육군", job="전산", seed=1):
    g = GameManager(seed=seed, save_manager=SaveManager(tempfile.mkdtemp()), autosave=False)
    g.new_game(branch, job)
    return g


class RuleTests(unittest.TestCase):
    def test_t01_air_force_jobs(self):
        self.assertEqual(data.jobs_for("공군"), ["보병", "취사", "전산", "운전", "정비"])
        self.assertEqual(data.JOB_NAMES["보병"]["공군"], "기지 방호")

    def test_t03_t04_career(self):
        g = new_game(job="전산")
        g.player.stats.update(intel=88, hp=60, mental=60)
        self.assertEqual(g.career(), "개발자")
        g.player.stats.update(intel=60, hp=80, mental=60)
        self.assertIn(g.career(), data.COMMON_CAREERS["hp"])

    def test_t05_promotion(self):
        p = Player("육군", "전산")
        p.progress = 3 / 18
        self.assertTrue(p.update_rank())
        self.assertEqual(p.rank, "일병")

    def test_t06_px_locked_for_private(self):
        p = Player("육군", "전산")
        p.train_count = 2
        self.assertNotIn("PX", p.available_actions())

    def test_t07_train_rule(self):
        p = Player("육군", "전산")
        self.assertEqual(p.available_actions(), ["훈련"])
        p.train_count = 2
        self.assertIn("심부름", p.available_actions())

    def test_t08_fail_on_zero(self):
        # 체력, 정신력 0은 판마다 한 번씩 구제되고, 그다음 0이면 입영통지서
        g = new_game()
        g.player.stats.update(hp=0, mental=0)
        self.assertFalse(g._check_fail())
        self.assertEqual((g.player.stats["hp"], g.player.stats["mental"]), (30, 30))
        g.player.stats.update(hp=0)
        self.assertTrue(g._check_fail())
        self.assertEqual(g.ending, data.FAIL_ENDING)

    def test_t09_low_intel_gets_notice(self):
        g = new_game()
        g.player.stats["intel"] = 50
        endings = {g.judge_ending() for _ in range(50)}
        self.assertTrue(endings <= {data.FAIL_ENDING, *data.RARE_ENDINGS})

    def test_t11_inventory_full(self):
        p = Player("육군", "전산")
        p.inventory = ["캔커피"] * data.INVENTORY_SIZE
        self.assertFalse(items.add_item(p, "핫팩"))

    def test_t12_t13_save_and_broken_file(self):
        folder = tempfile.mkdtemp()
        saver = SaveManager(folder)
        g = GameManager(seed=3, save_manager=saver)
        g.new_game("공군", "정비")
        saver.save(g.to_dict())
        g2 = GameManager(save_manager=saver)
        self.assertTrue(g2.load_game())
        self.assertEqual(g2.player.job, "정비")
        with open(saver.save_path, "w", encoding="utf-8") as f:
            f.write("{broken")
        self.assertIsNone(saver.load())

    def test_t14_npc_threads(self):
        g = new_game()
        for _ in range(20):
            g.state = "npc"
            g.start_npc_turn()
            self.assertTrue(g.poll_npc_turn(block=True))
            if g.state == "ending":
                break

    def test_t16_job_bonus(self):
        p = Player("육군", "전산")
        self.assertEqual(p.stats, {"hp": 70, "intel": 50, "mental": 70, "grudge": 0})

    def test_t19_branch_event_fail_grudge(self):
        p = Player("해병대", "보병")
        p.stats["hp"] = 35
        self.assertEqual(events.fail_grudge(p, "hp"), 20)

    def test_call_probability(self):
        self.assertEqual(events.call_probability("병장", 100), 0.0)
        self.assertAlmostEqual(events.call_probability("이병", 1000), data.CALL_MAX)

    def test_call_cooldown(self):
        g = new_game("육군")
        g.rng.random = lambda: 0.0  # 확률 판정은 늘 통과
        g.cycle = 5
        g.last_call_cycle = 4
        g.state = "evening"
        g.choose("PX")
        self.assertFalse(any("선임 집합" in l for l in g.log))

    def test_events_have_results_and_backgrounds(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.assertGreaterEqual(len(data.EVENTS), 30)
        for ev in data.EVENTS:
            self.assertTrue(os.path.exists(os.path.join(root, "assets", "bg", ev["bg"] + ".png")), ev["id"])
            for opt in ev["options"]:
                self.assertEqual(len(opt), 3, ev["id"])

    def test_unseen_event_first(self):
        import random
        em = events.EventManager(random.Random(0))
        pool = [e["id"] for e in data.EVENTS if "병장" in e["ranks"]]
        seen = set(pool[:-1])
        self.assertEqual(em.pick_event("병장", seen)["id"], pool[-1])

    def test_new_game_resets_previous_run(self):
        g = new_game()
        g.nco_offered = True
        g.done_branch_events = ["x"]
        g.seen_events = {"football"}
        g.new_game("공군", "정비")
        self.assertFalse(g.nco_offered)
        self.assertEqual(g.done_branch_events, [])
        self.assertEqual(g.seen_events, set())

    def test_career_preview_warns_low_intel(self):
        g = new_game()
        g.player.stats["intel"] = 60
        self.assertEqual(g.career_preview()[0], data.FAIL_ENDING)
        g.player.stats["intel"] = 90
        name, _ = g.career_preview()
        self.assertIn(name, data.CAREERS[g.player.job])

    def test_asset_registry_covers_every_background(self):
        import asset_manager
        used = {e["bg"] for e in data.EVENTS}
        for name in used:
            self.assertIn(f"bg/{name}", asset_manager.REGISTRY)
        rep = asset_manager.report()
        self.assertEqual(set(rep), {"bg", "chars", "ui"})

    def test_use_item(self):
        g = new_game()
        p = g.player
        p.inventory = ["캔커피", "집합 면제권"]
        before = p.stats["mental"]
        g.state = "day"
        g.use_item(0)
        self.assertEqual(p.inventory, ["집합 면제권"])
        self.assertEqual(p.stats["mental"], min(100, before + 15))
        g.use_item(0)  # 면제권은 직접 쓰지 않는다
        self.assertEqual(p.inventory, ["집합 면제권"])
        g.state = "minigame"
        self.assertIsNone(g.use_item(0))

    def test_grudge_gain_multiplier(self):
        p = Player("육군", "보병")
        p.change_stat("grudge", 10)
        self.assertEqual(p.stats["grudge"], 15)
        p.change_stat("grudge", -5)
        self.assertEqual(p.stats["grudge"], 10)
        p.rank = "병장"  # 병장은 같은 실수에도 덜 찍힌다 (10 x 1.5 x 0.4)
        p.change_stat("grudge", 10)
        self.assertEqual(p.stats["grudge"], 16)

    def test_high_stats_rise_slower_and_intel_decays(self):
        p = Player("육군", "보병")
        p.stats["intel"] = 85
        p.change_stat("intel", 5)
        self.assertEqual(p.stats["intel"], 88)
        p.stats["intel"] = 50
        p.change_stat("intel", 5)
        self.assertEqual(p.stats["intel"], 55)
        g = new_game("육군")
        before = g.player.stats["intel"]
        for _ in range(4):  # 공부 없이 아침만 네 번: 셋째 날부터 하루 1씩
            g._start_morning()
        self.assertEqual(g.player.stats["intel"], before - 2)

    def test_grudge_100_call_and_meeting(self):
        g = new_game()
        for n in range(1, 3):
            g.state = "evening"
            g.player.stats["grudge"] = 100
            g.choose("개인정비")
            self.assertEqual(g.grudge_calls, n)
            self.assertEqual(g.state, "npc")
            self.assertEqual(g.player.stats["grudge"], data.GRUDGE_CALL_AFTER)
            g.player.stats["mental"] = 90
        g.state = "evening"
        g.player.stats["grudge"] = 100
        g.choose("개인정비")
        self.assertEqual(g.state, "event")
        self.assertEqual(g.pending_event["id"], "jung_meeting")
        g.choose("1")  # 다른 부대 전입
        self.assertEqual(g.ending, data.FAIL_ENDING)
        self.assertIn("다른 부대 전입", g.log)

    def test_jung_meeting_essay_resets_count(self):
        g = new_game()
        g.grudge_calls = 3
        g.state = "event"
        g.pending_event = data.JUNG_MEETING
        g.player.stats["grudge"] = 70
        g.choose("0")
        self.assertEqual(g.grudge_calls, 0)
        self.assertEqual(g.player.stats["grudge"], 40)
        self.assertEqual(g.state, "npc")

    def test_stat_100_milestone_once(self):
        g = new_game()
        g.player.stats["hp"] = 100
        before = g.player.progress
        g._stat_milestones()
        self.assertIn("hp100", g.milestones)
        self.assertGreater(g.player.progress, before)
        after = g.player.progress
        g._stat_milestones()
        self.assertEqual(g.player.progress, after)

    def test_branch_only_events(self):
        import random
        em = events.EventManager(random.Random(1))
        for _ in range(200):
            ev = em.pick_event("상병", (), "육군")
            self.assertIn("육군", ev.get("branches", ["육군"]))

    def test_dialogue_variety_and_tiers(self):
        import random
        import dialogue
        rng = random.Random(0)
        last, seen = None, set()
        for _ in range(30):
            line = dialogue.pick_line("senior_kim", "김 병장", "갈구기", "이병", 50, rng, last)
            self.assertNotEqual(line, last)
            seen.add(line)
            last = line
        self.assertGreaterEqual(len(seen), 3)
        # 계급마다 다른 말
        for rank in dialogue.RANK_ORDER:
            got = {dialogue.pick_line("senior_kim", "김 병장", "갈구기", rank, 50, rng).split(": ", 1)[1]
                   for _ in range(30)}
            self.assertTrue(got & set(dialogue.NPC_LINES["senior_kim"]["갈구기"][rank]))
        friendly = dialogue.pick_line("senior_kim", "김 병장", "갈구기", "이병", 90, rng)
        self.assertIn(friendly.split(": ", 1)[1], dialogue.NPC_LINES["senior_kim"]["갈구기"]["friendly"])
        self.assertIsNone(dialogue.pick_line("junior_choi", "최 이병", "갈구기", "이병", 50, rng))

    def test_npc_names_follow_player_rank(self):
        import dialogue
        self.assertEqual(dialogue.display_name("senior_park", "박 상병", "이병"), "박 일병")
        self.assertEqual(dialogue.display_name("senior_park", "박 상병", "병장"), "박 병장")
        self.assertEqual(dialogue.display_name("peer_lee", "이 이병", "상병"), "이 상병")
        self.assertEqual(dialogue.display_name("junior_choi", "최 이병", "병장"), "최 상병")
        self.assertEqual(dialogue.display_name("sergeant_jung", "정 행보관", "병장"), "정 행보관")

    def test_minigame_pick_avoids_recent_and_mixes(self):
        import random
        import minigames
        rng = random.Random(0)
        recent, kinds = [], set()
        for _ in range(60):
            name = minigames.pick("정비", rng, recent)
            self.assertNotIn(name, recent)
            recent = (recent + [name])[-4:]
            kinds.add(name)
        self.assertGreaterEqual(len(kinds), 10)
        self.assertEqual(len(data.COMMON_MINIGAMES), 14)

    def test_quiz_mixes_formats(self):
        import random
        import quizzes
        rng = random.Random(3)
        q = quizzes.make_quiz("군대 상식 퀴즈", rng, 5)
        self.assertEqual(len(q), 5)
        self.assertEqual(len({x["label"] for x in q}), 5)  # 형식이 모두 다르게 섞인다
        for x in q:
            self.assertTrue(0 <= x["answer"] < len(x["options"]))
        for pool in quizzes.QUIZ_SETS["군대 상식 퀴즈"].values():
            for item in pool:
                self.assertLess(item[2], len(item[1]))

    def test_fourth_grudge_call_forces_transfer(self):
        g = new_game()
        g.grudge_calls_total = 3
        g.grudge_calls = 0  # 반성문으로 면담 횟수는 비웠어도
        g.state = "evening"
        g.player.stats.update(grudge=100, mental=90)
        g.choose("개인정비")
        self.assertEqual(g.pending_event["id"], "jung_final")
        self.assertEqual(len(g.scene()["options"]), 1)
        g.choose("0")
        self.assertEqual(g.ending, data.FAIL_ENDING)

    def test_sergeant_call_event(self):
        g = new_game()
        g.player.progress = 0.95
        g.player.update_rank()
        g.player.train_count = 2
        g.state = "day"
        g.choose("집합 걸기")
        self.assertEqual(g.pending_event["id"], "player_call")
        choi = next(n for n in g.npcs if n.rank == "후임")
        before = choi.affinity
        g.choose("2")  # PX 쏘기
        self.assertEqual(choi.affinity, before + 10)
        self.assertEqual(g.state, "evening")


if __name__ == "__main__":
    unittest.main()
