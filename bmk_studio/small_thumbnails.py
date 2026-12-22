"""비어 있는 라이브러리 160px 기본 썸네일을 원본에서 백그라운드 온디맨드로 재생성합니다."""
import io
import sqlite3
from collections import OrderedDict
from contextlib import closing
from pathlib import Path
from PySide6.QtCore import QObject, QThread, Signal, QTimer, Qt
from .core import connect_db, file_stamp, load_image


class SmallThumbnailJob(QThread):
    ready = Signal(str, object)
    failed = Signal(str)

    def __init__(self, database, paths, parent=None):
        super().__init__(parent)
        self.database = database
        self.paths = list(paths)

    def run(self):
        if not self.database:
            return
        from PIL import Image, ImageOps
        from .color import high_precision

        try:
            db_conn = connect_db(self.database, wal=False)
        except sqlite3.Error:
            return
        with closing(db_conn) as db:
            for path in self.paths:
                if self.isInterruptionRequested():
                    break
                try:
                    target = Path(path)
                    if not target.is_file():
                        self.failed.emit(path)
                        continue
                    stamp = file_stamp(target)
                    row = db.execute(
                        'SELECT thumbnail FROM image_index WHERE path=?',
                        (path,),
                    ).fetchone()
                    if row is not None and row[0]:
                        blob = row[0]
                    else:
                        if high_precision(target):
                            image = load_image(target)
                        else:
                            with Image.open(target) as source:
                                source.draft('RGB', (128, 128))
                                image = ImageOps.exif_transpose(source).convert('RGBA')
                        image.thumbnail((160, 160))
                        stream = io.BytesIO()
                        image.save(stream, format='PNG')
                        blob = stream.getvalue()
                        if stamp != file_stamp(target):
                            continue
                        with db:
                            db.execute(
                                'UPDATE image_index SET thumbnail=? '
                                'WHERE path=? AND (thumbnail IS NULL OR length(thumbnail)=0)',
                                (blob, path),
                            )
                    if stamp == file_stamp(target):
                        self.ready.emit(path, blob)
                except sqlite3.OperationalError:
                    # DB 잠금 등 일시 오류는 영구 실패로 고정하지 않고 다음 조회 때 재시도합니다.
                    continue
                except Exception:
                    self.failed.emit(path)


class SmallThumbnails(QObject):
    """화면에 보이는 라이브러리 카드 중 160px 썸네일이 비어 있는 항목을 온디맨드로 채웁니다."""

    ready_item = Signal(str, object)
    idle = Signal()

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.cache = OrderedDict()
        self.pending = OrderedDict()
        self.failed = set()
        self.job = None
        self.paused = False
        self._dropped = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.start)

    def get(self, path):
        if path in self.cache:
            self.cache.move_to_end(path)
            return self.cache[path]
        if self.paused or not self.view.database or path in self.failed:
            return None
        in_flight = (
            self.job is not None
            and not self.job.isInterruptionRequested()
            and path in self.job.paths
        )
        if not in_flight:
            if path in self.pending:
                self.pending.move_to_end(path)
            else:
                self.pending[path] = None
            while len(self.pending) > 256:
                self.pending.popitem(last=False)
                self._dropped = True
        if not self.job and not self.timer.isActive():
            self.timer.start(20)
        return None

    def start(self):
        if self.paused or self.job or not self.pending or not self.view.database:
            return
        # 최근 뷰포트가 요청한 카드(LIFO)부터 채워 스크롤 시 현재 화면 반응성을 높입니다.
        paths = [self.pending.popitem(last=True)[0] for _ in range(min(12, len(self.pending)))]
        job = SmallThumbnailJob(self.view.database, paths, self)
        self.job = job
        if self.view.owner:
            self.view.owner.jobs.append(job)
        job.ready.connect(self.ready)
        job.failed.connect(self.failed.add)

        def finish():
            was_interrupted = job.isInterruptionRequested()
            if self.view.owner and job in self.view.owner.jobs:
                self.view.owner.jobs.remove(job)
            if self.job is job:
                self.job = None
            job.deleteLater()
            if not self.paused and self.pending:
                self.timer.start(10)
            elif not self.paused and (self._dropped or was_interrupted):
                self._dropped = False
                self.view.viewport().update()
                self.idle.emit()
            elif not self.paused:
                self.idle.emit()

        job.finished.connect(finish)
        job.start()

    def ready(self, path, blob):
        if self.paused or not blob:
            return
        self.cache[path] = blob
        while len(self.cache) > 256:
            self.cache.popitem(last=False)
        if self.view.pages:
            self.view.pages.put_if_loaded(path, blob)
        self.view.records.icons.pop(path, None)
        item = (
            self.view.owner.library_items.get(path)
            if self.view.owner
            else next((i for i in self.view.records.rows if i.path == path), None)
        )
        if item is not None and 0 <= item.position < len(self.view.records.rows):
            index = self.view.records.index(item.position)
            self.view.records.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])
        self.ready_item.emit(path, blob)

    def invalidate(self, path):
        self.cache.pop(path, None)
        self.failed.discard(path)

    def clear(self):
        self.cache.clear()
        self.pending.clear()
        self.failed.clear()
        self._dropped = False

    def pause(self):
        self.paused = True
        self.timer.stop()
        self.pending.clear()
        if self.job:
            self.job.requestInterruption()

    def resume(self):
        self.paused = False
        self.failed.clear()
        self.view.records.icons.clear()
        self.view.viewport().update()
