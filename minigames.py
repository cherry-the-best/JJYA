"""미니게임 15종을 6가지 틀로 처리한다.

여기에는 판정 규칙만 둔다. 실제 화면(Canvas)은 ui.py가 그리고,
끝나면 점수 비율(0.0~1.0)을 grade()에 넘겨 상, 중, 하를 받는다.
"""

import data

RANK_LEVEL = {"이병": 0, "일병": 1, "상병": 2, "병장": 3}


class MiniGame:
    base_time = 20.0  # 초

    def __init__(self, name, rank):
        self.name = name
        # 계급이 오를수록 쉬워진다
        self.level = RANK_LEVEL[rank]
        self.time_limit = self.base_time + 3 * self.level

    def grade(self, ratio):
        if ratio >= 0.8:
            return "상"
        if ratio >= 0.5:
            return "중"
        return "하"


class SequenceGame(MiniGame):
    """순서 기억: 레시피, 차량 점검, 공구, 암구호."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.length = 7 - self.level  # 기억할 순서 수


class MashGame(MiniGame):
    """연타: 설거지, 포탄 나르기."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.target = 60 - 8 * self.level


class ReactionGame(MiniGame):
    """반응 클릭: 사격, 경계근무, 타이밍 사격."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.targets = 10
        self.window = 0.8 + 0.2 * self.level  # 클릭 허용 시간(초)


class FindGame(MiniGame):
    """찾기: 고장 부위, 불시 점검."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.spots = 5 - self.level // 2


class InputGame(MiniGame):
    """입력과 퀴즈: 파이썬 빈칸, 공문 타자, 상식 퀴즈."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.questions = 5


class LaneGame(MiniGame):
    """피하기: 3레인 장애물 피하기."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.speed = 8 - self.level
        self.obstacles = 20 - 3 * self.level


class GaugeGame(MiniGame):
    """각도 맞추기: 포 각도. 왔다 갔다 하는 바늘을 목표 구간에서 멈춘다."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.rounds = 5
        self.zone = 8 + 3 * self.level        # 목표 구간 폭(도)
        self.speed = 4.0 - 0.6 * self.level   # 50ms마다 움직이는 각도


class TypingGame(MiniGame):
    """타자: 공문 문장을 그대로 입력한다."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.sentences = 3
        self.time_limit = 45.0 + 5 * self.level


class TruckGame(LaneGame):
    """트럭 운전: 3레인 피하기에 연료 관리가 붙는다."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.fuel_drain = 0.45 - 0.07 * self.level  # 50ms마다 줄어드는 연료


class ServeGame(MiniGame):
    """배식: 병사마다 다른 주문을 맞춰 담는다."""

    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.target = 7 - self.level      # 이 인원만큼 배식하면 만점
        self.time_limit = 25.0


# ---------------------------------------------------------------- 공통 미니게임
class WakeGame(MiniGame):
    """기상나팔: 신호가 뜨는 순간 반응."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.rounds = 5
        self.good = 0.40 + 0.05 * self.level   # 이 초 안이면 만점


class SortGame(MiniGame):
    """관물대 정리: 물건을 알맞은 칸으로."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.target = 10 - self.level
        self.time_limit = 20.0


class CommandGame(MiniGame):
    """구령 따라하기: 구령에 맞는 방향키."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.count = 10
        self.window = 1.5 + 0.15 * self.level  # 구령 하나에 주어진 시간(초)


class RhythmGame(MiniGame):
    """제식 박자: 선에 닿을 때 스페이스."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.notes = 16
        self.speed = 9 - self.level             # 50ms마다 움직이는 칸
        self.hit_range = 28 + 6 * self.level    # 판정 폭(px)


class HoldGame(MiniGame):
    """수통 채우기: 누르고 있다가 목표에서 떼기."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.rounds = 4
        self.band = 10 + 2 * self.level          # 목표 높이 폭(%)


class CountGame(MiniGame):
    """보급품 세기: 잠깐 보고 개수 맞히기."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.rounds = 4
        self.show = 2.5 + 0.5 * self.level       # 보여 주는 시간(초)


class MathGame(MiniGame):
    """PX 계산: 물건값 더하기."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.questions = 5
        self.time_limit = 35.0 + 5 * self.level


class PaceGame(MiniGame):
    """행군 페이스: 흔들리는 표시를 초록 구간 안에."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.band = 70 + 15 * self.level         # 초록 구간 폭(px)
        self.time_limit = 15.0


class MazeGame(MiniGame):
    """철조망 통과: 미로 탈출."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.cols, self.rows = 13, 7
        self.time_limit = 30.0 + 5 * self.level


class OddGame(MiniGame):
    """짝 없는 물건 찾기."""
    def __init__(self, name, rank):
        super().__init__(name, rank)
        self.rounds = 5
        self.time_limit = 25.0 + 3 * self.level


KIND = {
    "레시피 순서 기억": SequenceGame, "차량 점검 순서": SequenceGame,
    "공구 순서 기억": SequenceGame, "암구호 외우기": SequenceGame,
    "설거지 연타": MashGame, "포탄 나르기 연타": MashGame,
    "사격": ReactionGame, "경계근무": ReactionGame,
    "포 각도 맞추기": GaugeGame, "공문 타자": TypingGame, "군용 트럭 운전": TruckGame,
    "배식": ServeGame,
    "계기판 고장 찾기": FindGame, "불시 점검": FindGame,
    "파이썬 빈칸 채우기": InputGame, "군대 상식 퀴즈": InputGame,
    "3레인 장애물 피하기": LaneGame,
    "기상나팔 반응": WakeGame, "관물대 정리": SortGame, "구령 따라하기": CommandGame,
    "제식 박자": RhythmGame, "수통 채우기": HoldGame, "보급품 세기": CountGame,
    "PX 계산": MathGame, "행군 페이스": PaceGame, "철조망 통과": MazeGame,
    "짝 없는 물건 찾기": OddGame,
}


def minigames_for(job):
    return data.JOB_MINIGAMES[job] + data.COMMON_MINIGAMES


def pick(job, rng, recent=()):
    """보직 미니게임과 공통 미니게임을 반반 확률로 고르고, 최근에 한 것은 피한다."""
    pool = data.JOB_MINIGAMES[job] if rng.random() < 0.5 else data.COMMON_MINIGAMES
    fresh = [n for n in pool if n not in recent] or [n for n in minigames_for(job) if n not in recent]
    return rng.choice(fresh or pool)


def create(name, rank):
    return KIND[name](name, rank)
