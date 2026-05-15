#!/usr/bin/env python3
"""poster-gen: AI 出底版 + PIL 贴真素材 海报生成器

用法:
  python3 poster_gen.py <config.yaml>

config.yaml 示例:
  size: 1024x1536
  output: poster.png
  slots:
    logo:
      path: assets/logo.png
      box: [60, 50, 240, 230]      # x0,y0,x1,y1
      mode: red_extract             # 透明抠红 / paste / fit
      bg: [15, 28, 60]              # 槽位背景色（覆盖 magenta 防溢出）
    qr:
      path: assets/qr.png
      box: [60, 1196, 340, 1476]
      mode: paste_square
      bg: [255, 255, 255]
    photos:
      - {path: assets/p1.jpg, box: [201, 769, 503, 939], mode: fit}
      - {path: assets/p2.jpg, box: [522, 769, 829, 939], mode: fit}
      - {path: assets/p3.jpg, box: [201, 952, 503, 1122], mode: fit}
      - {path: assets/p4.jpg, box: [522, 952, 829, 1122], mode: fit}
  prompt: |
    主题 + 文案 + 硬约束（见 README）
  azure:
    endpoint: https://kevinyan-3867-resource.services.ai.azure.com/openai/deployments/gpt-image-2/images/edits?api-version=2025-04-01-preview
    api_key_env: AZURE_FOUNDRY_KEY
    quality: high
"""

import sys, os, json, base64, time, uuid, mimetypes, io
import urllib.request, urllib.error
from pathlib import Path

try:
    import yaml
except ImportError:
    print("pip install pyyaml", file=sys.stderr); sys.exit(1)

from PIL import Image, ImageDraw, ImageOps
import numpy as np
from scipy import ndimage

MAGENTA = (255, 0, 255)


def make_placeholder(size, slots, out_path):
    """画占位图: 米黄底 + 6 个 magenta 槽位"""
    W, H = size
    im = Image.new('RGB', (W, H), (251, 244, 225))
    d = ImageDraw.Draw(im)
    boxes = [slots['logo']['box'], slots['qr']['box']] + [p['box'] for p in slots['photos']]
    for box in boxes:
        d.rectangle(box, fill=MAGENTA)
    im.save(out_path)
    return out_path


def call_image_edit(image_path, prompt, size, azure_cfg):
    """调 gpt-image-2 image edit"""
    api_key = os.environ.get(azure_cfg.get('api_key_env', 'AZURE_FOUNDRY_KEY'), '')
    if not api_key:
        print(f"missing env {azure_cfg.get('api_key_env')}", file=sys.stderr); sys.exit(2)

    with open(image_path, 'rb') as f:
        img_data = f.read()
    ctype = mimetypes.guess_type(image_path)[0] or 'image/png'
    boundary = '----poster' + uuid.uuid4().hex
    fields = {'prompt': prompt, 'n': '1',
              'size': f'{size[0]}x{size[1]}',
              'quality': azure_cfg.get('quality', 'high')}
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{os.path.basename(image_path)}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
        + img_data + b'\r\n')
    parts.append(f'--{boundary}--\r\n'.encode())
    body = b''.join(parts)
    req = urllib.request.Request(azure_cfg['endpoint'], body, {
        'api-key': api_key,
        'Content-Type': f'multipart/form-data; boundary={boundary}',
    })
    try:
        resp = urllib.request.urlopen(req, timeout=600)
        data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        print('HTTP', e.code, e.read().decode(errors='ignore'), file=sys.stderr)
        sys.exit(2)
    item = data['data'][0]
    if 'b64_json' in item:
        return base64.b64decode(item['b64_json'])
    raise RuntimeError('no b64_json in response')


def detect_magenta_regions(base):
    """numpy + scipy 检测连通块, 返回 [(x0,y0,x1,y1)]"""
    arr = np.array(base)
    r, g, b = arr[:,:,0], arr[:,:,1], arr[:,:,2]
    mask = (r > 200) & (g < 80) & (b > 200)
    labels, n = ndimage.label(mask)
    regions = []
    for i in range(1, n+1):
        ys, xs = np.where(labels == i)
        if len(xs) < 1000:
            continue
        regions.append((int(xs.min()), int(ys.min()),
                        int(xs.max()), int(ys.max())))
    return regions


def match_to_config(detected, configured):
    """把 AI 输出里检测到的槽位坐标 ↔ 配置里期望的槽位 按中心点最近匹配"""
    matched = {}
    used = set()
    for key, want in configured.items():
        if key == 'photos':
            continue
        wb = want['box']
        wcx, wcy = (wb[0]+wb[2])//2, (wb[1]+wb[3])//2
        best, best_d = None, float('inf')
        for i, r in enumerate(detected):
            if i in used:
                continue
            cx, cy = (r[0]+r[2])//2, (r[1]+r[3])//2
            d = (cx-wcx)**2 + (cy-wcy)**2
            if d < best_d:
                best_d, best = d, i
        if best is not None:
            matched[key] = detected[best]
            used.add(best)
    matched['photos'] = []
    photo_wants = configured.get('photos', [])
    for want in photo_wants:
        wb = want['box']
        wcx, wcy = (wb[0]+wb[2])//2, (wb[1]+wb[3])//2
        best, best_d = None, float('inf')
        for i, r in enumerate(detected):
            if i in used:
                continue
            cx, cy = (r[0]+r[2])//2, (r[1]+r[3])//2
            d = (cx-wcx)**2 + (cy-wcy)**2
            if d < best_d:
                best_d, best = d, i
        if best is not None:
            matched['photos'].append(detected[best])
            used.add(best)
    return matched


def cover_bg(target, region, color):
    d = ImageDraw.Draw(target)
    x0,y0,x1,y1 = region
    d.rectangle([x0-2, y0-2, x1+2, y1+2], fill=tuple(color))


def paste_red_extract(target, asset_path, region):
    """从黑底红 logo 抠红色像素"""
    img = Image.open(asset_path).convert('RGBA')
    arr = np.array(img)
    rr, gg, bb = arr[:,:,0], arr[:,:,1], arr[:,:,2]
    mk = (rr > 80) & (rr > gg + 30) & (rr > bb + 30) & (bb < 120)
    ys, xs = np.where(mk)
    if len(xs):
        crop = img.crop((max(0, xs.min()-30), max(0, ys.min()-30),
                         min(img.width, xs.max()+30), min(img.height, ys.max()+30)))
        a3 = np.array(crop)
        rr3, gg3, bb3 = a3[:,:,0], a3[:,:,1], a3[:,:,2]
        keep = (rr3 > 80) & (rr3 > gg3 + 30) & (rr3 > bb3 + 30) & (bb3 < 120)
        out = np.zeros((a3.shape[0], a3.shape[1], 4), dtype=np.uint8)
        out[keep] = [220, 50, 50, 255]
        img = Image.fromarray(out, 'RGBA')
    x0,y0,x1,y1 = region
    w, h = x1-x0, y1-y0
    img.thumbnail((w, h), Image.LANCZOS)
    target.paste(img, (x0 + (w-img.width)//2, y0 + (h-img.height)//2), img)


def paste_square(target, asset_path, region):
    """正方形精确缩放（QR）"""
    x0,y0,x1,y1 = region
    w, h = x1-x0, y1-y0
    side = min(w, h)
    img = Image.open(asset_path).convert('RGB').resize((side, side), Image.LANCZOS)
    target.paste(img, (x0 + (w-side)//2, y0 + (h-side)//2))


def paste_fit(target, asset_path, region):
    """ImageOps.fit 居中裁剪（实景图）"""
    x0,y0,x1,y1 = region
    w, h = x1-x0, y1-y0
    img = Image.open(asset_path).convert('RGB')
    target.paste(ImageOps.fit(img, (w, h), method=Image.LANCZOS), (x0, y0))


PASTERS = {
    'red_extract': paste_red_extract,
    'paste_square': paste_square,
    'fit': paste_fit,
}


def composite(base_bytes, slots, out_path):
    base = Image.open(io.BytesIO(base_bytes)).convert('RGB')
    detected = detect_magenta_regions(base)
    print(f'[detect] {len(detected)} magenta regions', file=sys.stderr)
    matched = match_to_config(detected, slots)

    if 'logo' in matched:
        cover_bg(base, matched['logo'], slots['logo'].get('bg', [255,255,255]))
        PASTERS[slots['logo'].get('mode', 'fit')](base, slots['logo']['path'], matched['logo'])
    if 'qr' in matched:
        cover_bg(base, matched['qr'], slots['qr'].get('bg', [255,255,255]))
        PASTERS[slots['qr'].get('mode', 'paste_square')](base, slots['qr']['path'], matched['qr'])
    for region, photo in zip(matched['photos'], slots.get('photos', [])):
        PASTERS[photo.get('mode', 'fit')](base, photo['path'], region)
    base.save(out_path)
    print(f'[done] {out_path}', file=sys.stderr)


def main():
    if len(sys.argv) < 2:
        print('Usage: poster_gen.py <config.yaml>', file=sys.stderr); sys.exit(1)
    cfg_path = Path(sys.argv[1]).resolve()
    cfg = yaml.safe_load(cfg_path.read_text())
    os.chdir(cfg_path.parent)

    sw, sh = [int(x) for x in cfg.get('size', '1024x1536').split('x')]
    slots = cfg['slots']
    out = cfg.get('output', 'poster.png')

    work = Path('.poster_work'); work.mkdir(exist_ok=True)
    placeholder = work / 'placeholder.png'
    base_out = work / 'base.png'

    print('[1/3] make placeholder', file=sys.stderr)
    make_placeholder((sw, sh), slots, placeholder)

    print('[2/3] gpt-image-2 image edit (60-180s)...', file=sys.stderr)
    base_bytes = call_image_edit(str(placeholder), cfg['prompt'], (sw, sh), cfg.get('azure', {}))
    base_out.write_bytes(base_bytes)

    print('[3/3] composite real assets', file=sys.stderr)
    composite(base_bytes, slots, out)


if __name__ == '__main__':
    main()
