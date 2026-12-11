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


def _extract_character_captions(info):
    """NovelAI V4/V5 characters 블록에서 (필드키, 캐릭터번호) -> 캡션 문자열 매핑을 추출합니다."""
    result = {}
    entries = (info or {}).get('characters')
    if not isinstance(entries, list):
        return result
    for block in entries:
        if not isinstance(block, dict):
            continue
        field = str(block.get('field') or '')
        if field not in ('v4_prompt', 'v4_negative_prompt'):
            continue
        chars = block.get('characters')
        if not isinstance(chars, list):
            continue
        for idx, item in enumerate(chars, 1):
            if isinstance(item, dict):
                text = str(item.get('char_caption') or '')
            elif isinstance(item, str):
                text = item
            else:
                text = ''
            result[(field, idx)] = text
    return result


def compute_prompt_diff_text(a_info, b_info, a_name='A', b_name='B'):
    """두 이미지 메타정보의 positive/negative 및 NovelAI 캐릭터 프롬프트 Diff와 태그 차이를 생성합니다."""
    items = [
        ('프롬프트', str((a_info or {}).get('positive') or ''), str((b_info or {}).get('positive') or '')),
        ('네거티브', str((a_info or {}).get('negative') or ''), str((b_info or {}).get('negative') or '')),
    ]
    a_chars = _extract_character_captions(a_info)
    b_chars = _extract_character_captions(b_info)
    for field, prefix in (('v4_prompt', '캐릭터'), ('v4_negative_prompt', '캐릭터 네거티브')):
        indices = sorted({idx for f, idx in (*a_chars.keys(), *b_chars.keys()) if f == field})
        for idx in indices:
            av = a_chars.get((field, idx), '')
            bv = b_chars.get((field, idx), '')
            if av or bv:
                label = f'{prefix} {idx} 프롬프트' if field == 'v4_prompt' else f'캐릭터 {idx} 네거티브'
                items.append((label, av, bv))

    has_any = any(av or bv for _, av, bv in items)
    if not has_any:
        return '두 이미지 모두 파일에 기록된 프롬프트/네거티브가 없습니다.'

    sections = []
    for label, a_val, b_val in items:
        if a_val == b_val:
            continue
        a_display = a_val if a_val else '(기록 없음)'
        b_display = b_val if b_val else '(기록 없음)'
        diff = compute_unified_diff(a_display, b_display, f'A ({a_name}) {label}', f'B ({b_name}) {label}')
        a_tags = _split_prompt_tags(a_val)
        b_tags = _split_prompt_tags(b_val)
        a_set, b_set = set(a_tags), set(b_tags)
        only_a = [t for t in dict.fromkeys(a_tags) if t not in b_set]
        only_b = [t for t in dict.fromkeys(b_tags) if t not in a_set]
        block = [f'=== {label} 차이 ===']
        if not a_val:
            block.append('· A: 기록 없음')
        if not b_val:
            block.append('· B: 기록 없음')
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
        for name in ('positive','negative','characters','source','size','settings','branches'):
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
