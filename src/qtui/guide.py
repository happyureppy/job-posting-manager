"""처음 실행할 때 뜨는 사용법. 왼쪽 메뉴 '사용법'으로 다시 볼 수 있다."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

STEPS = [
    ("검색 조건 정하기",
     "<b>설정</b>에서 검색어(예: 임베디드, 데이터 분석), 수집 사이트, 지역, 경력, 수집 건수를 정하고 "
     "<b>설정 저장</b>을 누르세요. 지역은 <b>지도에서 선택…</b>을 눌러 시·도 → 시·군·구 순서로 고릅니다."),
    ("공고 모으기",
     "<b>최신 공고</b>에서 <b>수집 시작</b>을 누르면 저장한 검색어로 선택한 사이트를 검색합니다. "
     "Chrome이 필요합니다. 진행 기록은 최신 공고 아래에 표시되며, <b>중지</b>를 누르면 진행 중인 요청을 마친 뒤 멈춥니다."),
    ("살펴보고 비교하기",
     "공고를 누르면 오른쪽에 근무지·경력·평점·통근이 보이고, 두 번 누르면 원문이 열립니다. "
     "위쪽 검색칸과 <b>마감 임박순 / 통근 짧은 순 / 평점 높은 순</b> 정렬로 좁혀 보세요."),
    ("마음에 드는 공고 남기기",
     "맨 왼쪽 <b>선택</b> 칸에 체크하고 <b>저장</b>을 누르거나, 오른쪽 상세 칸에 <b>지원 완료·메모</b>를 남기면 <b>저장 공고</b>에도 표시됩니다. 지원 완료한 공고는 초록 글씨로 보입니다. "
     "최신 공고 목록은 프로그램을 끄면 사라지지만, 저장 공고는 남습니다. <b>Excel 내보내기</b>는 저장한 공고 전체를 내보냅니다."),
    ("통근 시간과 기업 평점",
     "<b>평점 조회</b>는 잡플래닛 기업 평점을 가져옵니다 (키 필요 없음). "
     "직선거리와 <b>자동차 통근 시간</b>을 보려면 설정에 <b>카카오 REST API 키</b>(무료)와 출발지를 넣어야 합니다. "
     "두 조회 버튼은 체크한 공고에 적용됩니다. 체크가 없으면 화면에 보이는 공고 중 통근은 미조회 건을, 평점은 모든 회사를 조회합니다."),
]


class GuideDialog(QDialog):
    """다섯 단계 안내. '다시 표시하지 않음'을 체크하고 닫으면 다음부터 자동으로 뜨지 않는다."""
    def __init__(self, parent=None, has_key: bool = True, hidden: bool = False):
        super().__init__(parent)
        self.setWindowTitle("사용법")
        self.resize(660, 760)
        self.go_settings = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 18)
        lay.setSpacing(12)
        title = QLabel("채용공고 관리 사용법")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        sub = QLabel("다섯 단계면 바로 쓸 수 있습니다. 이 안내는 왼쪽 메뉴의 '사용법'에서 다시 볼 수 있습니다.")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        lay.addWidget(sub)

        holder = QWidget()
        holder.setObjectName("guideBody")
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 4, 8, 4)
        col.setSpacing(10)
        for i, (head, body) in enumerate(STEPS, 1):
            card = QFrame()
            card.setObjectName("card")
            row = QHBoxLayout(card)
            row.setContentsMargins(14, 12, 14, 12)
            row.setSpacing(12)
            num = QLabel(str(i))
            num.setObjectName("stepNum")
            num.setFixedSize(28, 28)
            num.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(num, 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(3)
            h = QLabel(head)
            h.setObjectName("stepHead")
            b = QLabel(body)
            b.setWordWrap(True)
            b.setTextFormat(Qt.TextFormat.RichText)
            text.addWidget(h)
            text.addWidget(b)
            row.addLayout(text, 1)
            col.addWidget(card)
        if not has_key:
            note = QLabel("지금은 카카오 API 키가 없어 통근 시간 계산이 꺼져 있습니다. 공고 수집과 평점은 바로 쓸 수 있습니다.")
            note.setObjectName("hint")
            note.setWordWrap(True)
            col.addWidget(note)
        col.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName("chipScroll")
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)

        bottom = QHBoxLayout()
        self.hide_box = QCheckBox("다시 표시하지 않음")
        self.hide_box.setChecked(hidden)
        bottom.addWidget(self.hide_box)
        bottom.addStretch(1)
        self.settings_btn = QPushButton("설정으로 이동")
        self.settings_btn.clicked.connect(self._to_settings)
        bottom.addWidget(self.settings_btn)
        self.close_btn = QPushButton("닫기")
        self.close_btn.setObjectName("primary")
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.accept)
        bottom.addWidget(self.close_btn)
        lay.addLayout(bottom)

    def _to_settings(self) -> None:
        self.go_settings = True
        self.accept()

    def dont_show_again(self) -> bool:
        return self.hide_box.isChecked()
