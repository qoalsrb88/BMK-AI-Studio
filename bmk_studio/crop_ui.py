"""Interactive crop overlay in image coordinates; never edits image pixels."""
import math
from PySide6.QtCore import Qt,QRectF,QPointF
from PySide6.QtGui import QColor,QPen,QPainterPath,QTransform

def snap_value(value,step):return int(math.floor(value/max(1,step)+.5)*max(1,step))

def bounded_box(box,size):
    x,y,w,h=map(lambda v:int(round(v)),box);iw,ih=map(int,size)
    w=max(1,min(iw,w));h=max(1,min(ih,h))
    return max(0,min(iw-w,x)),max(0,min(ih-h,y)),w,h

def anchored_box(anchor,point,size,ratio=0,step=1):
    iw,ih=size;ax,ay=anchor
    px=max(0,min(iw,snap_value(point[0],step)));py=max(0,min(ih,snap_value(point[1],step)))
    sx=-1 if px<ax else 1;sy=-1 if py<ay else 1
    available_w=iw-ax if sx>0 else ax;available_h=ih-ay if sy>0 else ay
    w=abs(px-ax);h=abs(py-ay)
    if ratio:
        w=max(w,h*ratio);h=w/ratio
        factor=min(1,available_w/max(w,1e-9),available_h/max(h,1e-9));w*=factor;h*=factor
    w=min(available_w,int(round(w)));h=min(available_h,int(round(h)))
    return int(ax if sx>0 else ax-w),int(ay if sy>0 else ay-h),int(w),int(h)

def edge_resized_box(before,edge,point,size,ratio=0,step=1):
    """상/하/좌/우 변(edge) 드래그에 따라 반대편 변을 고정해 새 크롭 영역을 계산합니다."""
    bx,by,bw,bh=map(int,before);iw,ih=map(int,size)
    x2,y2=bx+bw,by+bh
    px=max(0,min(iw,snap_value(point[0],step)));py=max(0,min(ih,snap_value(point[1],step)))
    if not ratio:
        if edge=='n':
            ny=max(0,min(y2-1,py));return bounded_box((bx,ny,bw,y2-ny),size)
        if edge=='s':
            ny2=max(by+1,min(ih,py));return bounded_box((bx,by,bw,ny2-by),size)
        if edge=='w':
            nx=max(0,min(x2-1,px));return bounded_box((nx,by,x2-nx,bh),size)
        if edge=='e':
            nx2=max(bx+1,min(iw,px));return bounded_box((bx,by,nx2-bx,bh),size)
        return bounded_box(before,size)
    # 비율 고정 시 반대편 변을 고정하고 직교 축 중심을 유지하며 이미지 경계 내로 비율을 맞춥니다.
    if edge in ('n','s'):
        max_h=y2 if edge=='n' else ih-by
        desired_h=max(1,min(max_h,(y2-py) if edge=='n' else (py-by)))
        cx=bx+bw/2.0
        max_half_w=min(cx,iw-cx)
        max_w=max(1.0,min(float(iw),max_half_w*2.0))
        if max_w<1.0:max_w=float(iw)
        h=min(float(desired_h),max_w/ratio)
        w=h*ratio
        w_i=max(1,min(iw,int(round(w))));h_i=max(1,min(max_h,int(round(h))))
        nx=int(round(cx-w_i/2.0))
        nx=max(0,min(iw-w_i,nx))
        ny=y2-h_i if edge=='n' else by
        return bounded_box((nx,ny,w_i,h_i),size)
    if edge in ('w','e'):
        max_w=x2 if edge=='w' else iw-bx
        desired_w=max(1,min(max_w,(x2-px) if edge=='w' else (px-bx)))
        cy=by+bh/2.0
        max_half_h=min(cy,ih-cy)
        max_h=max(1.0,min(float(ih),max_half_h*2.0))
        if max_h<1.0:max_h=float(ih)
        w=min(float(desired_w),max_h*ratio)
        h=w/ratio
        w_i=max(1,min(max_w,int(round(w))));h_i=max(1,min(ih,int(round(h))))
        ny=int(round(cy-h_i/2.0))
        ny=max(0,min(ih-h_i,ny))
        nx=x2-w_i if edge=='w' else bx
        return bounded_box((nx,ny,w_i,h_i),size)
    return bounded_box(before,size)

class CropInteraction:
    def init_crop(self):
        self.crop_rect=None;self.crop_drag=None;self.crop_snap=1;self.crop_space=False;self.crop_pan=None
        self.setMouseTracking(True)
    def set_crop_box(self,box):
        self.crop_rect=tuple(box) if box else None;self.viewport().update()
    def publish_crop(self,box):
        self.set_crop_box(box)
        if box and box[2]>=1 and box[3]>=1:self.cropChanged.emit(box)
    def crop_points(self):
        x,y,w,h=self.crop_rect
        return {'nw':(x,y),'ne':(x+w,y),'sw':(x,y+h),'se':(x+w,y+h)}
    def crop_edge_points(self):
        x,y,w,h=self.crop_rect
        return {'n':(x+w/2,y),'s':(x+w/2,y+h),'w':(x,y+h/2),'e':(x+w,y+h/2)}
    def crop_hit(self,point):
        if not self.crop_rect:return None
        # 코너 핸들(반경 12px)을 최우선으로 판정한 뒤 4방향 변 핸들/선분을 판정합니다.
        nearest=None;distance=12
        for name,xy in self.crop_points().items():
            mapped=self.mapFromScene(QPointF(*xy));d=math.hypot(mapped.x()-point.x(),mapped.y()-point.y())
            if d<distance:nearest=name;distance=d
        if nearest:return nearest
        edge_nearest=None;edge_dist=12
        for name,xy in self.crop_edge_points().items():
            mapped=self.mapFromScene(QPointF(*xy));d=math.hypot(mapped.x()-point.x(),mapped.y()-point.y())
            if d<edge_dist:edge_nearest=name;edge_dist=d
        if edge_nearest:return edge_nearest
        # 변 선분 위(수직 거리 7px 이내, 코너 제외 구간)도 변 핸들로 인식합니다.
        crop_vp=self.mapFromScene(QRectF(*self.crop_rect)).boundingRect().toRectF()
        px,py=point.x(),point.y()
        if crop_vp.left()+10<=px<=crop_vp.right()-10:
            if abs(py-crop_vp.top())<=7:return 'n'
            if abs(py-crop_vp.bottom())<=7:return 's'
        if crop_vp.top()+10<=py<=crop_vp.bottom()-10:
            if abs(px-crop_vp.left())<=7:return 'w'
            if abs(px-crop_vp.right())<=7:return 'e'
        if QRectF(*self.crop_rect).contains(self.mapToScene(point)):return 'move'
        return None
    def drawForeground(self,painter,rect):
        super().drawForeground(painter,rect)
        if not self.crop_mode or not self.crop_rect or self.image_rect.isEmpty():return
        image=self.mapFromScene(self.image_rect).boundingRect().toRectF()
        crop=self.mapFromScene(QRectF(*self.crop_rect)).boundingRect().toRectF()
        painter.save();painter.setWorldTransform(QTransform())
        outside=QPainterPath();outside.setFillRule(Qt.FillRule.OddEvenFill);outside.addRect(image);outside.addRect(crop)
        painter.fillPath(outside,QColor(0,0,0,140))
        painter.setPen(QPen(QColor('#55b6ff'),1.5));painter.setBrush(Qt.BrushStyle.NoBrush);painter.drawRect(crop)
        painter.setPen(QPen(QColor(255,255,255,90),1))
        for i in (1,2):
            x=crop.x()+crop.width()*i/3;y=crop.y()+crop.height()*i/3
            painter.drawLine(QPointF(x,crop.top()),QPointF(x,crop.bottom()))
            painter.drawLine(QPointF(crop.left(),y),QPointF(crop.right(),y))
        painter.setPen(QPen(QColor('#15324a'),1));painter.setBrush(QColor('#70c3ff'))
        for xy in self.crop_points().values():
            point=self.mapFromScene(QPointF(*xy));painter.drawRect(QRectF(point.x()-4,point.y()-4,8,8))
        # 상/하/좌/우 변 중앙 핸들 (크롭 영역이 충분할 때 겹치지 않도록 표시)
        if crop.width()>=28:
            for name in ('n','s'):
                pt=self.mapFromScene(QPointF(*self.crop_edge_points()[name]))
                painter.drawRoundedRect(QRectF(pt.x()-8,pt.y()-3,16,6),2,2)
        if crop.height()>=28:
            for name in ('w','e'):
                pt=self.mapFromScene(QPointF(*self.crop_edge_points()[name]))
                painter.drawRoundedRect(QRectF(pt.x()-3,pt.y()-8,6,16),2,2)
        painter.restore()
    def mousePressEvent(self,event):
        if self.crop_mode and not self.image_rect.isEmpty():
            self.setFocus();position=event.position().toPoint()
            if event.button()==Qt.MouseButton.MiddleButton or (event.button()==Qt.MouseButton.LeftButton and self.crop_space):
                self.crop_pan=position;self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor);event.accept();return
            if event.button()==Qt.MouseButton.LeftButton:
                point=self.mapToScene(position);hit=None if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else self.crop_hit(position)
                if not hit and not self.image_rect.contains(point):event.accept();return
                before=self.crop_rect;step=1 if event.modifiers() & Qt.KeyboardModifier.AltModifier else self.crop_snap
                if hit=='move':
                    self.crop_drag={'mode':'move','offset':(point.x()-before[0],point.y()-before[1]),'before':before}
                elif hit in ('n','s','w','e'):
                    self.crop_drag={'mode':'edge','edge':hit,'before':before}
                else:
                    anchor=self.crop_points()[{'nw':'se','ne':'sw','sw':'ne','se':'nw'}[hit]] if hit else (max(0,min(int(self.image_rect.width()),snap_value(point.x(),step))),max(0,min(int(self.image_rect.height()),snap_value(point.y(),step))))
                    self.crop_drag={'mode':'resize' if hit else 'new','anchor':anchor,'before':before}
                cursor=(Qt.CursorShape.SizeAllCursor if hit=='move'
                        else Qt.CursorShape.SizeVerCursor if hit in ('n','s')
                        else Qt.CursorShape.SizeHorCursor if hit in ('w','e')
                        else Qt.CursorShape.CrossCursor)
                self.viewport().setCursor(cursor)
                event.accept();return
        super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        position=event.position().toPoint()
        if self.crop_pan is not None:
            delta=position-self.crop_pan;self.crop_pan=position
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x());self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y());event.accept();return
        if self.crop_mode:
            if self.crop_drag:
                point=self.mapToScene(position);step=1 if event.modifiers() & Qt.KeyboardModifier.AltModifier else self.crop_snap
                size=(int(self.image_rect.width()),int(self.image_rect.height()));drag=self.crop_drag
                if drag['mode']=='move':
                    x=snap_value(point.x()-drag['offset'][0],step);y=snap_value(point.y()-drag['offset'][1],step)
                    box=bounded_box((x,y,*drag['before'][2:]),size)
                elif drag['mode']=='edge':
                    box=edge_resized_box(drag['before'],drag['edge'],(point.x(),point.y()),size,self.ratio,step)
                else:box=anchored_box(drag['anchor'],(point.x(),point.y()),size,self.ratio,step)
                if box[2]>=1 and box[3]>=1:self.publish_crop(box)
                event.accept();return
            hit=self.crop_hit(position)
            cursor=(Qt.CursorShape.OpenHandCursor if self.crop_space
                    else Qt.CursorShape.SizeAllCursor if hit=='move'
                    else Qt.CursorShape.SizeVerCursor if hit in ('n','s')
                    else Qt.CursorShape.SizeHorCursor if hit in ('w','e')
                    else Qt.CursorShape.SizeFDiagCursor if hit in ('nw','se')
                    else Qt.CursorShape.SizeBDiagCursor if hit in ('ne','sw')
                    else Qt.CursorShape.CrossCursor)
            self.viewport().setCursor(cursor)
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if self.crop_pan is not None and event.button() in (Qt.MouseButton.LeftButton,Qt.MouseButton.MiddleButton):
            self.crop_pan=None;self.viewport().setCursor(Qt.CursorShape.CrossCursor);event.accept();return
        if self.crop_drag and event.button()==Qt.MouseButton.LeftButton:
            self.mouseMoveEvent(event);self.crop_drag=None;event.accept();return
        super().mouseReleaseEvent(event)
    def keyPressEvent(self,event):
        if self.crop_mode:
            if event.key()==Qt.Key.Key_Space:self.crop_space=True;self.viewport().setCursor(Qt.CursorShape.OpenHandCursor);event.accept();return
            if event.key()==Qt.Key.Key_Escape and self.crop_drag:
                before=self.crop_drag['before'];self.crop_drag=None
                if before:self.publish_crop(before)
                else:
                    self.cropChanged.emit((0,0,int(self.image_rect.width()),int(self.image_rect.height())));self.set_crop_box(None)
                event.accept();return
            directions={Qt.Key.Key_Left:(-1,0),Qt.Key.Key_Right:(1,0),Qt.Key.Key_Up:(0,-1),Qt.Key.Key_Down:(0,1)}
            if self.crop_rect and event.key() in directions:
                dx,dy=directions[event.key()];step=self.crop_snap*(10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
                x,y,w,h=self.crop_rect;self.publish_crop(bounded_box((x+dx*step,y+dy*step,w,h),(self.image_rect.width(),self.image_rect.height())));event.accept();return
        super().keyPressEvent(event)
    def keyReleaseEvent(self,event):
        if event.key()==Qt.Key.Key_Space and not event.isAutoRepeat():self.crop_space=False;self.viewport().unsetCursor()
        super().keyReleaseEvent(event)
    def focusOutEvent(self,event):
        self.crop_space=False;self.crop_pan=None;self.crop_drag=None
        super().focusOutEvent(event)
