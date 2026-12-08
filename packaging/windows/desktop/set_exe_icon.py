# Replace the icon group in a Windows exe with the images in an .ico file (pure Python via lief; no Wine).
import sys, struct, lief
exe, ico, out = sys.argv[1], sys.argv[2], sys.argv[3]
d = open(ico, 'rb').read()
n = struct.unpack('<H', d[4:6])[0]
imgs = []
for i in range(n):
    w, h, cc, res, planes, bits, size, off = struct.unpack('<BBBBHHII', d[6+16*i:22+16*i])
    imgs.append(dict(w=w, h=h, cc=cc, planes=planes, bits=bits, data=d[off:off+size]))
pe = lief.PE.parse(exe)
root = pe.resources
types = {t.id: t for t in root.childs}
icon_dir, grp_dir = types[3], types[14]
lang = icon_dir.childs[0].childs[0].id
for c in list(icon_dir.childs):
    icon_dir.delete_child(c)
ids = []
for k, im in enumerate(imgs):
    nid = k + 1
    node = lief.PE.ResourceDirectory(nid)
    leaf = lief.PE.ResourceData(); leaf.id = lang; leaf.content = im["data"]
    node.add_child(leaf)
    icon_dir.add_child(node)
    ids.append(nid)
g = struct.pack('<HHH', 0, 1, len(imgs))
for nid, im in zip(ids, imgs):
    g += struct.pack('<BBBBHHIH', im["w"], im["h"], im["cc"], 0, im["planes"] or 1, im["bits"] or 32, len(im["data"]), nid)
for grp in grp_dir.childs:
    for leaf in grp.childs:
        leaf.content = g
pe.write(out)
print("wrote", out, "images:", [(im["w"] or 256) for im in imgs])
