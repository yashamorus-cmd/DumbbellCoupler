"""Муфта для з'єднання двох гантелей в одну штангу — накручується на різьбу грифів.

З обох боків внутрішня різьба (як у гайки-«зірки»), посередині суцільна
перегородка-упор: кожен гриф закручується до неї.

Запуск:  blender -b -P coupler.py
Результат: coupler.stl, coupler.blend, preview.png, preview_section.png поруч зі скриптом.

Тестове кільце (та сама різьба наскрізь, висота TEST_LEN = 20 мм) — щоб перевірити зазор:
         blender -b -P coupler.py -- test
Результат: coupler_test.stl, coupler_test.blend, preview_test.png, preview_test_section.png.
Усі розміри в міліметрах — міняй параметри нижче.

ВАЖЛИВО: заміряй різьбу на кінці свого грифа (там, де накручується гайка):
  THREAD_D  — зовнішній діаметр різьби штангенциркулем по вершинах;
  PITCH     — крок: відстань між сусідніми витками (або 10 витків / 10).
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

# ---------- параметри ----------
THREAD_D = 32.3      # зовнішній діаметр різьби (заміряно по фото з лінійкою)
PITCH = 6.3          # крок різьби (заміряно: 6.26 мм; можливо 1/4" = 6.35)
THREAD_H = 3.4       # глибина витка (заміряно: (32.3 - 25.5) / 2)
CLEAR = 0.4          # радіальний зазор під друк (туго — збільш до 0.5)
# профіль витка на грифі (заміряно по фото): виток товстий, западина вузька
TOOTH_CREST_W = 2.2  # ширина витка біля вершини
GROOVE_ROOT_W = 1.7  # ширина западини на дні (між витками біля основи)
AX_CLEAR = 0.3       # осьовий зазор: виток у муфті ширший на стільки
LEFT_HAND = False    # True, якщо гайка на грифі закручується проти годинникової
THREAD_LEN = 40.0    # глибина різьби з кожного боку
WALL_SEP = 10.0      # товщина перегородки посередині
OD = 52.0            # зовнішній діаметр муфти
GRIP_N = 12          # кількість поздовжніх рифлень для хвату
GRIP_R = 2.5         # радіус рифлення
CHAMFER = 1.5        # фаска на вході

TEST = "test" in sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else False
TEST_LEN = 20.0      # висота тестового кільця (~3 витки)

L = TEST_LEN if TEST else 2 * THREAD_LEN + WALL_SEP
SUF = "_test" if TEST else ""
CAM_K = 0.8 if TEST else 1.0   # тестове кільце мале — камера ближче
HERE = os.path.dirname(os.path.abspath(__file__))

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.preferences.filepaths.save_version = 0   # без резервних *.blend1

AX = (0, math.pi / 2, 0)   # циліндр уздовж X


def cyl(r, depth, loc, rot=(0, 0, 0), verts=128, name="c"):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=depth,
                                        location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    return o


def box(size, loc, name="b"):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.active_object
    o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    o.name = name
    return o


def cone(r1, r2, depth, loc, rot, name="cone"):
    bpy.ops.mesh.primitive_cone_add(vertices=128, radius1=r1, radius2=r2,
                                    depth=depth, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    return o


def apply_bool(target, tool, op, keep=False):
    m = target.modifiers.new("bool", "BOOLEAN")
    m.operation = op
    m.solver = "EXACT"
    m.object = tool
    bpy.context.view_layer.objects.active = target
    bpy.ops.object.modifier_apply(modifier=m.name)
    if not keep:
        bpy.data.objects.remove(tool, do_unlink=True)


# частки кроку для профілю «гвинта», який вирізаємо (= виток грифа + осьовий зазор)
_C = (TOOTH_CREST_W + AX_CLEAR) / PITCH          # плоска вершина
_R = max(0.02, (GROOVE_ROOT_W - AX_CLEAR) / PITCH)  # плоске дно
_F = (1.0 - _C - _R) / 2                          # кожен бік витка
assert _F > 0.02, "профіль не влазить у крок — перевір TOOTH_CREST_W/GROOVE_ROOT_W"


def profile(t):
    """Трапецієвидний профіль витка, t∈[0,1) → 0 (дно) … 1 (вершина)."""
    t %= 1.0
    if t < _R / 2:
        return 0.0
    t -= _R / 2
    if t < _F:
        return t / _F
    t -= _F
    if t < _C:
        return 1.0
    t -= _C
    if t < _F:
        return 1.0 - t / _F
    return 0.0


def threaded_rod(x0, x1, name="rod"):
    """Гвинт (форма грифа + зазор) уздовж X від x0 до x1 — його віднімаємо з муфти."""
    r_root = THREAD_D / 2 - THREAD_H + CLEAR
    r_crest = THREAD_D / 2 + CLEAR
    seg = 96
    steps = max(2, int(math.ceil((x1 - x0) / (PITCH / 16))))
    hand = -1.0 if LEFT_HAND else 1.0
    verts, faces = [], []
    for j in range(steps + 1):
        x = x0 + (x1 - x0) * j / steps
        for i in range(seg):
            a = 2 * math.pi * i / seg
            # права різьба: вершина витка зсувається на +PITCH за оберт проти год. (від +X)
            t = (x - hand * PITCH * a / (2 * math.pi)) / PITCH
            r = r_root + (r_crest - r_root) * profile(t)
            verts.append((x, r * math.cos(a), r * math.sin(a)))
    for j in range(steps):
        for i in range(seg):
            a = j * seg + i
            b = j * seg + (i + 1) % seg
            faces.append((a, b, b + seg, a + seg))
    c0 = len(verts)
    verts.append((x0, 0, 0))
    c1 = len(verts)
    verts.append((x1, 0, 0))
    top = steps * seg
    for i in range(seg):
        faces.append((c0, (i + 1) % seg, i))
        faces.append((c1, top + i, top + (i + 1) % seg))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    # невеликий поворот, щоб грані гвинта не збігалися з гранями фасок (стабільніше булеві операції)
    o.rotation_euler = (0.0123 + 0.0071 * (x0 > 0), 0, 0)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.transform_apply(rotation=True)
    o.select_set(False)
    return o


def lathe(profile_rx, seg=128, name="lathe"):
    """Тіло обертання навколо осі X із замкненого профілю [(r, x), ...] (r=0 — на осі)."""
    verts, faces, rings = [], [], []
    for r, x in profile_rx:
        if r == 0:
            rings.append([len(verts)])
            verts.append((x, 0, 0))
        else:
            ring = []
            for i in range(seg):
                a = 2 * math.pi * i / seg
                ring.append(len(verts))
                verts.append((x, r * math.cos(a), r * math.sin(a)))
            rings.append(ring)
    for ra, rb in zip(rings, rings[1:]):
        for i in range(seg):
            if len(ra) == 1:
                faces.append((ra[0], rb[(i + 1) % seg], rb[i]))
            elif len(rb) == 1:
                faces.append((ra[i], ra[(i + 1) % seg], rb[0]))
            else:
                faces.append((ra[i], ra[(i + 1) % seg], rb[(i + 1) % seg], rb[i]))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    return o


# тіло: труба з фасками 1 мм на торцях
R = OD / 2
body = lathe([(0, -L / 2), (R - 1, -L / 2), (R, -L / 2 + 1),
              (R, L / 2 - 1), (R - 1, L / 2), (0, L / 2)], name="Coupler")

# рифлення зовні для хвату рукою
for k in range(GRIP_N):
    a = 2 * math.pi * (k + 0.5) / GRIP_N
    g = cyl(GRIP_R, L - 2 * 4, (0, (R + 0.6) * math.cos(a), (R + 0.6) * math.sin(a)),
            AX, 32)
    apply_bool(body, g, "DIFFERENCE")

# різьба з обох боків; між ними лишається суцільна перегородка WALL_SEP
# спершу фаски-заходки (щоб гриф легко ловив різьбу), потім сама різьба
for s in (-1, 1):
    d = CHAMFER + THREAD_H + 1.0   # на 1 мм виходить за торець (45°)
    ch = cone(THREAD_D / 2 + CLEAR + CHAMFER + 1.0, THREAD_D / 2 - THREAD_H, d,
              (s * (L / 2 + 1.0 - d / 2), 0, 0), (0, -s * math.pi / 2, 0))
    apply_bool(body, ch, "DIFFERENCE")
if TEST:   # тестове кільце: різьба наскрізь, без перегородки
    apply_bool(body, threaded_rod(-L / 2 - 2.5, L / 2 + 2.5), "DIFFERENCE")
else:      # з обох боків; між ними лишається суцільна перегородка WALL_SEP
    for s in (-1, 1):
        inner = s * WALL_SEP / 2
        outer = s * (L / 2 + 2.5)
        x0, x1 = min(inner, outer), max(inner, outer)
        apply_bool(body, threaded_rod(x0, x1), "DIFFERENCE")

# прибрати мікроскопічні вироджені грані після булевих операцій
_bm = bmesh.new()
_bm.from_mesh(body.data)
bmesh.ops.remove_doubles(_bm, verts=_bm.verts, dist=0.002)
bmesh.ops.dissolve_degenerate(_bm, edges=_bm.edges, dist=0.002)
_bm.to_mesh(body.data)
_bm.free()

# перевірка герметичності сітки
_bm = bmesh.new()
_bm.from_mesh(body.data)
NONMANIFOLD = sum(1 for e in _bm.edges if not e.is_manifold)
_bm.free()

# ---------- експорт ----------
# STL — вертикально, готовий до слайсера: вісь різьби вздовж Z, торець стоїть на столі (z = 0).
# Друкувати саме так і БЕЗ підтримок: з внутрішньої різьби їх не вийняти.
from mathutils import Matrix
stand = body.copy()
stand.data = body.data.copy()
bpy.context.collection.objects.link(stand)
stand.data.transform(Matrix.Translation((0, 0, L / 2)) @ Matrix.Rotation(-math.pi / 2, 4, "Y"))
bpy.ops.object.select_all(action="DESELECT")
stand.select_set(True)
bpy.ops.wm.stl_export(filepath=os.path.join(HERE, f"coupler{SUF}.stl"),
                      export_selected_objects=True, global_scale=1.0)
bpy.data.objects.remove(stand)

# ---------- превʼю ----------
scene = bpy.context.scene
scene.unit_settings.scale_length = 0.001
scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"
scene.display.shading.color_type = "SINGLE"
scene.display.shading.single_color = (0.85, 0.45, 0.15)
scene.display.shading.show_cavity = True
scene.render.resolution_x = 1200
scene.render.resolution_y = 800
cam_data = bpy.data.cameras.new("cam")
cam_data.lens = 50
cam_data.clip_end = 5000
cam = bpy.data.objects.new("cam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam


def shoot(loc, target, path):
    cam.location = Vector(loc) * CAM_K
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = os.path.join(HERE, path)
    bpy.ops.render.render(write_still=True)


shoot((150, -150, 90), (0, 0, 0), f"preview{SUF}.png")

# розріз навпіл — видно різьбу і перегородку
sec = body.copy()
sec.data = body.data.copy()
sec.name = "Coupler_section"
scene.collection.objects.link(sec)
body.hide_render = True
apply_bool(sec, box((L + 20, OD + 20, OD + 20), (0, -(OD + 20) / 2, 0)), "DIFFERENCE")
shoot((60, -170, 60), (0, 0, 0), f"preview{SUF}_section.png")
body.hide_render = False
# у .blend розріз лишається поруч із деталлю, щоб у Blender було видно нутрощі
sec.location.y = OD + 15

# в'юпорт Blender: суцільне затінення з кольором і камера на обидва об'єкти
from mathutils import Euler
for scr in bpy.data.screens:
    for area in scr.areas:
        if area.type != "VIEW_3D":
            continue
        sp = area.spaces[0]
        sp.shading.type = "SOLID"
        sp.shading.color_type = "SINGLE"
        sp.shading.single_color = (0.85, 0.45, 0.15)
        sp.shading.show_cavity = True
        sp.clip_start = 0.1
        sp.clip_end = 10000
        r3 = sp.region_3d
        r3.view_location = (0, (OD + 15) / 2, 0)
        r3.view_distance = (L + OD) * 2.2
        r3.view_rotation = Euler((math.radians(62), 0, math.radians(-30))).to_quaternion()
        r3.view_perspective = "PERSP"

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, f"coupler{SUF}.blend"))

v = len(body.data.vertices)
dims = body.dimensions
print(f"OK nonmanifold={NONMANIFOLD} verts={v} dims={dims.x:.1f} x {dims.y:.1f} x {dims.z:.1f} mm")
