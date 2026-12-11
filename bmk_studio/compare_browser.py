"""Read-only A/B originals with normalized, synchronized pan and zoom."""
import json
from pathlib import Path
from PySide6.QtCore import Qt,Signal
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QCheckBox,QSplitter,QPlainTextEdit,QDialogButtonBox,QTabWidget
from .dialogs import ImageCanvas
from .note_sync import compute_unified_diff
from .note_sync_ui import apply_unified_diff_highlights
from .ui_helpers import fit_to_screen


def _split_prompt_tags(text):
    return [part.strip() for part in str(text or '').replace('\n', ',').split(',') if part.strip()]


def compute_prompt_diff_text(a_info, b_info, a_name='A', b_name='B'):
    """두 이미지 메타정보의 positive/negative 텍스트 Diff와 태그 추가/제거 요약을 생성합니다."""
    sections = []
    for key, label in (('positive', '프롬프트'), ('negative', '네거티브')):
        a_val = str((a_info or {}).get(key) or '')
        b_val = str((b_info or {}).get(key) or '')
        if a_val == b_val:
            continue
        diff = compute_unified_diff(a_val, b_val, f'A ({a_name}) {label}', f'B ({b_name}) {label}')
        a_tags = _split_prompt_tags(a_val)
        b_tags = _split_prompt_tags(b_val)
        a_set, b_set = set(a_tags), set(b_tags)
        only_a = [t for t in dict.fromkeys(a_tags) if t not in b_set]
        only_b = [t for t in dict.fromkeys(b_tags) if t not in a_set]
        block = [f'=== {label} 차이 ===']
        if only_a:
            block.append('- A에만 있음: ' + ', '.join(only_a))
        if only_b:
            block.append('+ B에만 있음: ' + ', '.join(only_b))
        block.append(diff)
        sections.append('\n'.join(block))
    return '\n\n'.join(sections) if sections else '프롬프트와 네거티브가 서로 같습니다.'


class CompareCanvas(ImageCanvas):
    changed=Signal()
    def wheelEvent(self,event):
        scale=self.transform().m11()
        if (event.angleDelta().y()>0 and scale<32) or (event.angleDelta().y()<0 and scale>.02):super().wheelEvent(event)
        self.changed.emit()

class BrowserCompareDialog(QDialog):
    def __init__(self,a,b,parent=None):
        super().__init__(parent);self.setWindowTitle('A/B 원본 비교 · 프롬프트 및 생성 정보 차이');fit_to_screen(self,1200,850);self.syncing=False
        layout=QVBoxLayout(self);self.sync=QCheckBox('확대·이동 동기화 · 이미지 너비와 중심의 상대 위치 기준');self.sync.setChecked(True);layout.addWidget(self.sync)
        a_name,b_name=Path(a[0]).name,Path(b[0]).name
        label=QLabel(f'A: {a_name}    /    B: {b_name}\n원본 읽기 전용 · 비교 미리보기 최대 2048px · 비율이 다른 이미지는 상대 위치를 맞춥니다.');label.setWordWrap(True);layout.addWidget(label)
        vsplit=QSplitter(Qt.Orientation.Vertical)
        split=QSplitter();vsplit.addWidget(split);self.canvases=[]
        for path,info,image in (a,b):
            canvas=CompareCanvas();canvas.display(image);split.addWidget(canvas);self.canvases.append(canvas)
            canvas.changed.connect(lambda c=canvas:self.synchronize(c))
            for bar in (canvas.horizontalScrollBar(),canvas.verticalScrollBar()):bar.valueChanged.connect(lambda value,c=canvas:self.synchronize(c))
        self.info_tabs=QTabWidget()
        self.prompt_diff=QPlainTextEdit();self.prompt_diff.setReadOnly(True);self.prompt_diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.prompt_diff.setPlainText(compute_prompt_diff_text(a[1],b[1],a_name,b_name))
        apply_unified_diff_highlights(self.prompt_diff)
        self.info_tabs.addTab(self.prompt_diff,'프롬프트 Diff')
        text=QPlainTextEdit();text.setReadOnly(True);self.diff_details=text
        left,right=a[1],b[1];differences=[]
        for name in ('positive','negative','source','size','settings','branches'):
            av,bv=left.get(name),right.get(name)
            if av!=bv:
                render=lambda value:json.dumps(value,ensure_ascii=False,indent=2) if value else '정보 없음'
                differences.append(f'[{name}]\nA: {render(av)}\nB: {render(bv)}')
        text.setPlainText('\n\n'.join(differences) or '비교한 생성 정보가 같습니다. 정보가 없는 경우에도 동일하게 표시됩니다.')
        self.info_tabs.addTab(text,'생성 정보 차이')
        vsplit.addWidget(self.info_tabs);vsplit.setSizes([520,240]);layout.addWidget(vsplit,1)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('닫기')
        buttons.rejected.connect(self.reject);layout.addWidget(buttons)
    def showEvent(self,event):
        super().showEvent(event);self.syncing=True
        for canvas in self.canvases:canvas.fitInView(canvas.sceneRect(),Qt.AspectRatioMode.KeepAspectRatio)
        self.syncing=False
    def synchronize(self,source):
        if self.syncing or not self.sync.isChecked() or len(self.canvases)<2:return
        self.syncing=True
        try:
            target=next(c for c in self.canvases if c is not source);a=source.sceneRect();b=target.sceneRect()
            if a.isEmpty() or b.isEmpty():return
            center=source.mapToScene(source.viewport().rect().center());transform=source.transform()
            factor=a.width()/b.width();transform.scale(factor,factor);target.setTransform(transform)
            target.centerOn(center.x()/a.width()*b.width(),center.y()/a.height()*b.height())
        finally:self.syncing=False
