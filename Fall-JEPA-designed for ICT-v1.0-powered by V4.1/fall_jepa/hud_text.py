from functools import lru_cache
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


@lru_cache(maxsize=32)
def _font(size, bold=False):
    windows = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    for path in (windows / ('segoeuib.ttf' if bold else 'segoeui.ttf'),
                 '/usr/share/fonts/truetype/dejavu/DejaVuSans' + ('-Bold.ttf' if bold else '.ttf')):
        if Path(path).is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def _mark(draw, x, y, marker, color, radius=3):
    if marker == 'now':
        draw.line((x-radius, y, x+radius, y), fill=color, width=1)
        draw.line((x, y-radius, x, y+radius), fill=color, width=1)
    elif marker == 'mid':
        draw.line([(x,y-radius), (x+radius,y), (x,y+radius), (x-radius,y), (x,y-radius)], fill=color, width=1)
    elif marker == 'end':
        draw.rectangle((x-radius,y-radius,x+radius,y+radius), outline=color)
    else:
        draw.ellipse((x-1, y-1, x+1, y+1), fill=color)


def _path_plot(draw, bounds, points, observed, color):
    x, y, right, bottom = bounds
    draw.rounded_rectangle(bounds, radius=3, fill=(31,44,50), outline=(66,83,90))
    coordinates = np.asarray(points, dtype=float)
    low, high = coordinates.min(axis=0), coordinates.max(axis=0)
    span = np.maximum(high-low, 1.)
    factor = min((right-x-12) / span[0], (bottom-y-12) / span[1])
    screen = np.rint((coordinates-(low+high)/2)*factor + [(x+right)/2,(y+bottom)/2]).astype(int)
    pixels = [tuple(map(int, pair)) for pair in screen]
    draw.line(pixels, fill=color, width=1)
    forecasts = pixels[1:] if observed else pixels
    for px, py in forecasts:
        _mark(draw, px, py, 'step', color)
    if observed:
        _mark(draw, *pixels[0], 'now', (249,249,240))
    _mark(draw, *forecasts[3], 'mid', color)
    _mark(draw, *forecasts[-1], 'end', color)


@lru_cache(maxsize=48)
def hud_tile(width, mode, title, reason, score, current, future, curve, eta, horizon, person, color,
             forecast=None):
    compact = mode == 'compact'
    if compact:
        pad, title_size, reason_size, score_size, text_size, tiny = 8, 15, 10, 24, 10, 9
    elif mode == 'medium':
        pad, title_size, reason_size, score_size, text_size, tiny = 12, 20, 12, 32, 12, 10
    else:
        pad, title_size, reason_size, score_size, text_size, tiny = 16, 25, 15, 43, 15, 12
    image = Image.new('RGBA', (width, 580), (15,24,29,255))
    draw = ImageDraw.Draw(image)
    light, muted, grid = (240,247,247), (177,196,201), (61,79,84)
    inner = width - 2*pad
    def text(x, y, value, size=text_size, color=muted, bold=False, max_width=None, anchor='lt'):
        font = _font(size, bold)
        while max_width and size > 8 and draw.textlength(value, font=font) > max_width:
            size -= 1
            font = _font(size, bold)
        draw.text((x,y), value, font=font, fill=color, anchor=anchor)
    y = pad
    if not compact:
        label = 'Fall-JEPA   /   Track ' + str(person) if person else 'Fall-JEPA'
        text(pad, y, label, tiny, muted, True)
        y += tiny + 7
    band_height = title_size + reason_size + (9 if compact else 15)
    draw.rounded_rectangle((pad-3,y-2,width-pad+3,y+band_height-3), radius=4,
                           fill=tuple(round(c*.14+19) for c in color))
    text(pad+3, y, title, title_size, color, True, inner-6)
    text(pad+3, y+title_size+2, reason, reason_size, color, False, inner-6)
    y += band_height
    score_label = 'Combined risk'
    label_y = y+(score_size-text_size)//2
    text(pad,label_y,score_label,text_size,light,True)
    num_x = pad+draw.textlength(score_label,font=_font(text_size,True))+8
    number = '--' if score is None else str(score)
    number_y = label_y if score is None else y
    text(num_x,number_y,number,text_size if score is None else score_size,light,True)
    number_font = _font(text_size if score is None else score_size,True)
    text(num_x+draw.textlength(number,font=number_font)+4,label_y,'pts / 100',text_size)
    y += score_size+(3 if compact else 7)
    pct = lambda value: '--' if value is None else f'{value:.1f}%'
    text(pad,y,f'Model   Now {pct(current)}   |   Next 1 s {pct(future)}',text_size,max_width=inner)
    y += text_size+4
    text(pad,y,'Future risk',tiny)
    chart_x = pad+round(draw.textlength('Future risk',font=_font(tiny)))+7 if compact else pad
    top = y if compact else y+tiny+5
    chart_height = 10 if compact else 23 if mode == 'medium' else 32
    bottom = top+chart_height
    for fraction in (0., .5, 1.):
        row = round(bottom-fraction*chart_height)
        draw.line((chart_x,row,width-pad,row), fill=grid)
    if curve:
        pixels=[(chart_x+i*(width-pad-chart_x)/max(1,len(curve)-1),bottom-v*chart_height) for i,v in enumerate(curve)]
        if len(pixels)>1:
            draw.line(pixels, fill=color,width=2)
    y = bottom+4
    if not compact:
        text(pad,y,f'+{horizon/8:.3f} s',tiny)
        text(width-pad,y,f'+{horizon:.2f} s',tiny,anchor='rt')
        y += tiny+5
    if forecast is not None:
        source, index, count, observed, points, offsets = forecast
        dx, dy = offsets[-1]
        heading = 'Track estimate / warm-up' if source == 'track' else 'F42 motion forecast'
        if index is not None and count:
            heading += f'   ·   Path {index+1}/{count}'
        draw.line((pad,y,width-pad,y),fill=grid)
        y += 3 if compact else 7
        text(pad,y,heading, text_size, light, True, inner)
        y += text_size+4
        plot_w = 50 if compact else 67 if mode=='medium' else 91
        plot_h = 33 if compact else 42 if mode=='medium' else 54
        _path_plot(draw,(pad,y,pad+plot_w,y+plot_h),points,observed,color)
        start_x = pad+plot_w+6
        span_w = width-pad-start_x
        text(start_x, y, 'Path detail   /   ' + ('now to step 8' if observed else 'step 1 to step 8'),tiny,light,max_width=span_w)
        def axis(value, positive, negative):
            return f'{abs(value):.1f}% {positive if value >= 0 else negative}' if abs(value)>=.05 else '0.0%'
        text(start_x,y+tiny+3,axis(dx,'right','left')+'   '+axis(dy,'down','up'),tiny,max_width=span_w)
        if not compact:
            text(start_x,y+2*(tiny+3),'of frame width / height',tiny,max_width=span_w)
        y += plot_h+3
        step = horizon*1000/8
        if not compact:
            text(pad,y,'Step / time (ms)     X, Y offsets (% of frame)',tiny,light,max_width=inner)
            y += tiny + 5
        for start in (1,5):
            for col in range(4):
                i = start+col
                cell_x = pad+round(inner*col/4)
                _mark(draw,cell_x+3,y+tiny//2, 'mid' if i==4 else 'end' if i==8 else 'step',color)
                value = f'{i}  +{i*step:.0f}'
                text(cell_x+9,y,value,tiny,light,max_width=inner/4-10)
                if not compact:
                    ox, oy = offsets[i-1]
                    delta = f'{ox:+.1f}, {oy:+.1f}'.replace('-0.0', '0.0')
                    text(cell_x+9,y+tiny+1,delta,tiny,muted,max_width=inner/4-10)
            y += tiny+2 if compact else 2*tiny+7
        if not compact:
            text(pad,y,'+X right   +Y down     ·     Cross = observed center' if observed else '+X right   +Y down     ·     Offsets from step 1',tiny,max_width=inner)
            y += tiny+4
        else:
            text(pad,y,'Step / ms   ·   + observed' if observed else 'Step / ms',tiny)
            if eta is not None:
                text(width-pad,y,f'ETA {eta:.3f}s',tiny,anchor='rt')
            y += tiny+3
    if not compact:
        window=f'Forecast window  {horizon:.1f} s'
        if eta is not None:
            window+=f'   |   Trajectory ETA {eta:.3f} s'
        text(pad,y,window,tiny,max_width=inner)
        y += tiny+6
    age_x = pad+round(draw.textlength('Age',font=_font(tiny)))+5
    latency_label = pad+inner//2
    latency_x = latency_label+round(draw.textlength('Inference',font=_font(tiny)))+5
    text(pad,y,'Age',tiny)
    text(latency_label,y,'Inference',tiny)
    telemetry_y = y
    height = y+tiny+pad
    image = image.crop((0,0,width,height))
    mask = Image.new('L',image.size,0)
    ImageDraw.Draw(mask).rounded_rectangle((0,0,width-1,height-1),radius=6 if compact else 10,fill=255)
    draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((0,8,3,height-9),radius=1,fill=(*color,255))
    return np.ascontiguousarray(np.asarray(image)[...,2::-1]),np.asarray(mask),telemetry_y,age_x,latency_x,tiny
