"""Local wildcard editor with a reviewable, seeded expansion."""
import os,random,uuid
from pathlib import Path
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPlainTextEdit,QSpinBox,QPushButton,QComboBox,QDialogButtonBox,QMessageBox)
from .prompt_tools import wildcard_path,expand_wildcards
from .ui_helpers import fit_to_screen

class WildcardDialog(QDialog):
    def __init__(self,folder,positive,negative,parent=None,on_insert=None):
        super().__init__(parent);self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True);self._on_insert=on_insert
        self.setWindowTitle('와일드카드 편집 / 확장 미리보기');fit_to_screen(self,780,760);layout=QVBoxLayout(self)
        layout.addWidget(QLabel('작업 칸의 __이름__을 로컬 TXT의 한 줄로 바꿉니다. # 주석과 빈 줄은 제외합니다.'))
        self.files=QComboBox();self.files.addItem('저장된 파일 선택')
        for path in sorted(self.folder.rglob('*.txt')):self.files.addItem(path.relative_to(self.folder).with_suffix('').as_posix())
        layout.addWidget(self.files);self.name=QLineEdit();self.name.setPlaceholderText('와일드카드 이름 (예: clothes/color)');layout.addWidget(self.name)
        self.entries=QPlainTextEdit();self.entries.setPlaceholderText('선택할 내용을 한 줄씩 입력');layout.addWidget(self.entries,2)
        file_row=QHBoxLayout()
        save=QPushButton('와일드카드 파일 저장');save.clicked.connect(self.save_file);file_row.addWidget(save)
        self.insert_button=QPushButton('작업 칸에 __이름__ 삽입');self.insert_button.setToolTip('현재 와일드카드 토큰을 선택한 작업 칸에 삽입합니다.')
        self.insert_button.clicked.connect(self.insert_token);file_row.addWidget(self.insert_button)
        layout.addLayout(file_row);self.files.currentTextChanged.connect(self.read_file)
        row=QHBoxLayout();self.target=QComboBox();self.target.addItems(['작업 프롬프트','작업 네거티브']);row.addWidget(self.target)
        self.seed=QSpinBox();self.seed.setRange(0,2147483647);row.addWidget(QLabel('시드'));row.addWidget(self.seed)
        self.random_seed_button=QPushButton('랜덤 시드');self.random_seed_button.setToolTip('무작위 시드를 뽑아 즉시 확장 미리보기를 갱신합니다.')
        self.random_seed_button.clicked.connect(self.randomize_seed);row.addWidget(self.random_seed_button)
        preview=QPushButton('확장 미리보기');preview.clicked.connect(self.preview);row.addWidget(preview);layout.addLayout(row)
        self.originals=[positive,negative];self.result=None;self.used=[];self.inserted_tokens=[]
        self.output=QPlainTextEdit();self.output.setReadOnly(True);layout.addWidget(self.output,3)
        self.status=QLabel('미리보기 후 적용하면 해당 작업 칸만 변경됩니다. 원본 메타데이터는 유지됩니다.');self.status.setWordWrap(True);layout.addWidget(self.status)
        controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Apply|QDialogButtonBox.StandardButton.Cancel);layout.addWidget(controls)
        self.apply=controls.button(QDialogButtonBox.StandardButton.Apply);self.apply.setText('이 결과를 작업 칸에 적용');self.apply.setEnabled(False)
        self.apply.clicked.connect(self.accept);controls.rejected.connect(self.reject)
        self.target.currentIndexChanged.connect(self.invalidate);self.seed.valueChanged.connect(self.invalidate)
        self.entries.textChanged.connect(self.invalidate);self.name.textChanged.connect(self.invalidate)
    def invalidate(self,*args):self.result=None;self.apply.setEnabled(False)
    def read_file(self,name):
        if self.files.currentIndex()==0:return
        try:
            path=wildcard_path(self.folder,name)
            if path.stat().st_size>1024*1024:raise ValueError('파일은 최대 1 MB입니다.')
            self.name.setText(name);self.entries.setPlainText(path.read_text(encoding='utf-8-sig'))
        except (OSError,ValueError) as exc:QMessageBox.warning(self,'와일드카드',str(exc))
    def save_file(self):
        temporary=None
        try:
            path=wildcard_path(self.folder,self.name.text().strip());text=self.entries.toPlainText()
            if len(text.encode('utf-8'))>1024*1024:raise ValueError('파일은 최대 1 MB입니다.')
            path.parent.mkdir(parents=True,exist_ok=True);temporary=path.with_name(uuid.uuid4().hex+'.tmp')
            with temporary.open('x',encoding='utf-8') as stream:stream.write(text)
            os.replace(temporary,path);self.invalidate();self.status.setText('저장 완료: '+str(path))
            name=path.relative_to(self.folder).with_suffix('').as_posix()
            if self.files.findText(name)<0:self.files.addItem(name)
        except (OSError,ValueError) as exc:QMessageBox.warning(self,'와일드카드',str(exc))
        finally:
            if temporary:temporary.unlink(missing_ok=True)
    def insert_token(self):
        """현재 입력/선택된 와일드카드 이름의 __이름__ 토큰을 대상 작업 칸에 삽입합니다."""
        raw_name=self.name.text().strip()
        if not raw_name and self.files.currentIndex()>0:
            raw_name=self.files.currentText().strip()
        try:
            wildcard_path(self.folder,raw_name)
        except ValueError as exc:
            self.status.setText(str(exc));return False
        token=f'__{raw_name}__'
        idx=self.target.currentIndex()
        if callable(self._on_insert):
            updated=self._on_insert(idx,token)
            if not isinstance(updated,str):
                self.status.setText('편집 대상이 변경되어 삽입을 취소했습니다.')
                return False
            self.originals[idx]=updated
        else:
            cur=self.originals[idx]
            sep='' if (not cur or cur.endswith((',',' ','\n','\t'))) else ', '
            self.originals[idx]=cur+sep+token
        self.inserted_tokens.append((idx,token))
        self.invalidate()
        self.status.setText(f'{self.target.currentText()}에 {token} 삽입 완료 · 확장 미리보기로 결과를 확인하세요.')
        return True
    def randomize_seed(self):
        """무작위 시드를 선택하고 즉시 확장 미리보기를 갱신합니다."""
        new_seed=random.randint(0,2147483647)
        if new_seed==self.seed.value():
            new_seed=(new_seed+1)%2147483647
        self.seed.setValue(new_seed)
        self.preview()
    def preview(self):
        self.invalidate()
        try:
            self.result,self.used=expand_wildcards(self.originals[self.target.currentIndex()],self.folder,self.seed.value())
            self.output.setPlainText(self.result);self.status.setText(f'시드 {self.seed.value()} · {len(self.used)}개 확장. 저장된 파일 내용이 사용됩니다.');self.apply.setEnabled(True)
        except (OSError,ValueError) as exc:self.output.clear();self.status.setText(str(exc))
