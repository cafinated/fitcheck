"""Fitcheck tagger and search embedder on Modal.

Deploy:   modal deploy modal_app/tagger.py
Secrets:  a Modal secret named "fitcheck" with SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, FITCHECK_API_TOKEN

Pipeline per image (runs on CPU; Modal needs a card on file for GPUs):
  1. outfit filter (FashionCLIP zero-shot + amount of clothing pixels)
  2. garment segmentation (segformer_b2_clothes)
  3. per garment: color from pixels (k-means in LAB), and FashionCLIP zero-shot for
     type, pattern, fabric, fit, sleeve, neckline, length; plus a crop embedding
  4. whole outfit: occasion, season, style, vibe, palette, gender, accessories,
     Indian ensemble, using FashionCLIP + hashtags/caption + post date
  5. video frames: keep the 3 best frames per video, delete the rest
"""
from __future__ import annotations

import io
import json
import os
import pathlib
from datetime import datetime, timezone

try:
    import modal
except ImportError:  # running on GitHub Actions (see modal_app/run_local.py): make the Modal decorators no-ops
    import types

    def _passthrough(*a, **k):
        if len(a) == 1 and callable(a[0]) and not k:
            return a[0]
        return lambda f: f

    class _Stub:
        """Accepts any Modal call chain (Image.debian_slim().pip_install()..., app.cls(...), ...)."""
        def __init__(self, *a, **k): pass
        def __call__(self, *a, **k): return self
        def __getattr__(self, name):
            return _passthrough if name in ("cls", "function", "local_entrypoint") else self

    modal = types.SimpleNamespace(Image=_Stub(), App=_Stub, Secret=_Stub(), Cron=_Stub,
                                  enter=_passthrough, method=_passthrough, asgi_app=_passthrough)

MODEL_VERSION = "fclip-segb2-v2"
CLIP_ID = "patrickjohncyh/fashion-clip"
SEG_ID = "mattmdjaga/segformer_b2_clothes"
VOCAB_LOCAL = pathlib.Path(__file__).resolve().parent.parent / "vocab" / "vocab.json"


def _download():
    from transformers import CLIPModel, CLIPProcessor, SegformerForSemanticSegmentation, SegformerImageProcessor
    CLIPModel.from_pretrained(CLIP_ID); CLIPProcessor.from_pretrained(CLIP_ID)
    SegformerForSemanticSegmentation.from_pretrained(SEG_ID); SegformerImageProcessor.from_pretrained(SEG_ID)


image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install("torch==2.5.1", "transformers==4.46.3", "pillow", "numpy<2", "supabase==2.*",
                 "fastapi[standard]", "requests")
    .run_function(_download)
    .add_local_file(str(VOCAB_LOCAL), "/root/vocab.json")
)
app = modal.App("fitcheck", image=image)
secret = modal.Secret.from_name("fitcheck")

# ---------- thresholds (tune after phase 0) ----------
TH = {"garment": 0.25, "pattern": 0.30, "fabric": 0.30, "fit": 0.30, "sleeve": 0.35, "neckline": 0.30,
      "length": 0.30, "occasion": 0.22, "season": 0.40, "style": 0.20, "vibe": 0.20, "palette": 0.35,
      "gender": 0.70, "accessory": 0.62, "outfit": 0.50, "indian": 0.55}
# Garment types that only make sense for one gender, or only in an Indian outfit. Used to stop
# e.g. "kitten heels" on a menswear look or "dhoti pants" on a London street-style photo.
WOMEN_ONLY = {"camisole", "crop top", "tube top", "halter top", "corset top", "bodysuit", "blouse", "saree blouse",
              "leggings", "mini skirt", "midi skirt", "maxi skirt", "pleated skirt", "pencil skirt", "denim skirt",
              "slip skirt", "palazzo", "sharara", "gharara", "lehenga skirt", "mini dress", "midi dress", "maxi dress",
              "slip dress", "bodycon dress", "wrap dress", "shirt dress", "sundress", "evening gown", "playsuit",
              "saree", "kurti", "anarkali", "salwar kameez", "dupatta", "stiletto heels", "block heels",
              "kitten heels", "ballet flats", "mules", "potli bag", "clutch", "biker shorts"}
MEN_ONLY = {"sherwani", "pathani suit", "bandhgala", "turban"}
INDIAN_ONLY = {"saree blouse", "salwar", "churidar", "palazzo", "sharara", "gharara", "dhoti pants", "lehenga skirt",
               "saree", "kurta", "kurti", "anarkali", "salwar kameez", "sherwani", "pathani suit", "dupatta",
               "nehru jacket", "bandhgala", "juttis", "kolhapuris", "potli bag", "turban"}
FESTIVE_WORDS = ("wedding", "shaadi", "sangeet", "mehendi", "mehndi", "haldi", "diwali", "holi", "navratri", "garba",
                 "eid", "festive", "pooja", "puja", "karwa", "rakhi", "raksha", "durga", "ethnic", "traditional",
                 "lehenga", "saree", "sherwani", "kurta", "couture", "baraat", "reception")
SEG_REGIONS = {1: "hat", 3: "sunglasses", 4: "upper", 5: "skirt", 6: "pants", 7: "dress", 8: "belt",
               9: "shoes", 10: "shoes", 16: "bag", 17: "scarf"}
PERSON_IDS = {2, 11, 12, 13, 14, 15}
MIN_AREA = {"shoes": 0.002, "sunglasses": 0.001, "belt": 0.001, "hat": 0.003, "bag": 0.004}
REGION_FALLBACK = {"upper": "top", "skirt": "bottom", "pants": "bottom", "dress": "dress", "shoes": "shoes",
                   "bag": "bag", "hat": "hat", "scarf": "accessory", "belt": "accessory", "sunglasses": "accessory"}
DETAIL_REGIONS = {"sleeve": {"upper", "dress"}, "neckline": {"upper", "dress"},
                  "length": {"upper", "dress", "skirt"}, "fit": {"upper", "dress", "skirt", "pants"},
                  "fabric": {"upper", "dress", "skirt", "pants", "scarf", "bag", "shoes"},
                  "pattern": {"upper", "dress", "skirt", "pants", "scarf", "bag"}}


def vec_str(v) -> str:
    return "[" + ",".join(f"{x:.5f}" for x in v) + "]"


def srgb_to_lab(rgb):
    import numpy as np
    c = rgb.astype("float32") / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]], dtype="float32")
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883], dtype="float32")
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


class Vocab:
    def __init__(self, raw: dict):
        import numpy as np
        self.raw = raw
        self.types = raw["garment_types"]
        self.colors = raw["colors"]
        self.color_lab = srgb_to_lab(np.array([c["rgb"] for c in self.colors], dtype="uint8"))
        self.occasions = raw["occasions"]

    def prompts(self):
        r = self.raw
        out = {
            "garment": [f"a photo of a {t['name']}" for t in self.types],
            "pattern": ["a plain solid colour garment" if p == "solid" else f"a garment with a {p} pattern" for p in r["patterns"]],
            "fabric": [f"a garment made of {f}" for f in r["fabrics"]],
            "fit": [f"a {f} garment" for f in r["fits"]],
            "sleeve": [f"a top with {s}" for s in r["sleeves"]],
            "neckline": [f"a top with a {n}" for n in r["necklines"]],
            "length": [f"a {l} garment" for l in r["lengths"]],
            "occasion": [f"a photo of a person wearing {o['prompt']}" for o in r["occasions"]],
            "season": [f"a photo of a person wearing {s['prompt']}" for s in r["seasons"]],
            "style": [f"a photo of a {s} style outfit" for s in r["styles"]],
            "vibe": [f"a photo of a {v} outfit" for v in r["vibes"]],
            "palette": [f"a photo of an outfit in {p}" for p in r["palettes"]],
            "gender": ["a photo of a woman's outfit", "a photo of a man's outfit"],
            "accessory": [a["prompt"] for a in r["accessories"]],
            "accessory_base": ["a photo of a person wearing an outfit"],
            "outfit_pos": ["a photo of a person wearing an outfit", "a full body fashion photo of a person",
                           "a mirror selfie showing an outfit", "a street style photo of a person"],
            "outfit_neg": ["a photo of food", "a landscape photo", "a screenshot of text", "a meme",
                           "a product photo of clothes on a plain background", "a close-up photo of a face",
                           "a photo of a room interior", "a photo of a pet", "a photo of a car",
                           "a group photo of many people far away", "a close-up of a makeup product"],
            "indian": [f"a photo of a person wearing a {n}" for n in
                       ["saree", "lehenga", "kurta set", "anarkali suit", "sherwani", "salwar kameez"]]
                      + ["a photo of a person wearing western clothes", "a photo of a person wearing jeans and a t-shirt",
                         "a photo of a person wearing a coat and trousers", "a photo of a person wearing a suit and tie",
                         "a photo of a person wearing a dress", "a photo of a person wearing streetwear",
                         "a photo of a person wearing a shirt and shorts"],
        }
        return out

    def names(self, kind):
        r = self.raw
        return {"garment": [t["name"] for t in self.types], "pattern": r["patterns"], "fabric": r["fabrics"],
                "fit": r["fits"], "sleeve": r["sleeves"], "neckline": r["necklines"], "length": r["lengths"],
                "occasion": [o["name"] for o in r["occasions"]], "season": [s["name"] for s in r["seasons"]],
                "style": r["styles"], "vibe": r["vibes"], "palette": r["palettes"], "gender": r["genders"],
                "accessory": [a["name"] for a in r["accessories"]],
                "indian": ["saree", "lehenga skirt", "kurta", "anarkali", "sherwani", "salwar kameez"] + [None] * 7}[kind]

    def color_name(self, lab):
        import numpy as np
        d = ((self.color_lab - lab) ** 2).sum(axis=1)
        return self.colors[int(np.argmin(d))]["name"]


@app.cls(cpu=4.0, memory=8192, secrets=[secret], timeout=6 * 3600, scaledown_window=60)
class Tagger:
    @modal.enter()
    def load(self):
        import torch
        from supabase import create_client
        from transformers import CLIPModel, CLIPProcessor, SegformerForSemanticSegmentation, SegformerImageProcessor
        self.torch = torch
        self.dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.clip = CLIPModel.from_pretrained(CLIP_ID).to(self.dev).eval()
        self.cproc = CLIPProcessor.from_pretrained(CLIP_ID)
        self.seg = SegformerForSemanticSegmentation.from_pretrained(SEG_ID).to(self.dev).eval()
        self.sproc = SegformerImageProcessor.from_pretrained(SEG_ID)
        names = {int(k): v.lower() for k, v in self.seg.config.id2label.items()}
        print("segmentation labels:", names)
        # Map by label name so a different label order can't silently break regions.
        by_name = {"hat": "hat", "sunglasses": "sunglasses", "upper-clothes": "upper", "skirt": "skirt",
                   "pants": "pants", "dress": "dress", "belt": "belt", "left-shoe": "shoes", "right-shoe": "shoes",
                   "bag": "bag", "scarf": "scarf"}
        global SEG_REGIONS, PERSON_IDS
        if any(n in by_name for n in names.values()):
            SEG_REGIONS = {i: by_name[n] for i, n in names.items() if n in by_name}
            PERSON_IDS = {i for i, n in names.items() if n in ("hair", "face", "left-leg", "right-leg", "left-arm", "right-arm")}
        vp = VOCAB_LOCAL if VOCAB_LOCAL.is_file() else pathlib.Path("/root/vocab.json")  # repo copy, or Modal's
        self.vocab = Vocab(json.loads(vp.read_text()))
        self.sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
        self.text = {k: self._embed_text(v) for k, v in self.vocab.prompts().items()}
        self.tag_ids = self._load_tag_ids()

    # ---------- model helpers ----------
    def _embed_text(self, texts):
        t = self.torch
        with t.no_grad():
            inp = self.cproc(text=texts, return_tensors="pt", padding=True, truncation=True).to(self.dev)
            e = self.clip.get_text_features(**inp)
        return e / e.norm(dim=-1, keepdim=True)

    def _embed_images(self, imgs):
        t = self.torch
        with t.no_grad():
            inp = self.cproc(images=imgs, return_tensors="pt").to(self.dev)
            e = self.clip.get_image_features(**inp)
        return e / e.norm(dim=-1, keepdim=True)

    def _probs(self, img_emb, kind, idx=None):
        txt = self.text[kind] if idx is None else self.text[kind][idx]
        return (100.0 * img_emb @ txt.T).softmax(dim=-1)

    def _segment(self, img):
        t = self.torch
        with t.no_grad():
            inp = self.sproc(images=img, return_tensors="pt").to(self.dev)
            logits = self.seg(**inp).logits
            up = t.nn.functional.interpolate(logits, size=img.size[::-1], mode="bilinear", align_corners=False)
        return up.argmax(dim=1)[0].cpu().numpy()

    def _load_tag_ids(self):
        rows, start = [], 0
        while True:
            chunk = self.sb.table("tags").select("id,kind,name").range(start, start + 999).execute().data
            rows += chunk
            if len(chunk) < 1000:
                break
            start += 1000
        return {(r["kind"], r["name"]): r["id"] for r in rows}

    # ---------- per image ----------
    def _colors(self, arr, mask):
        import numpy as np
        px = arr[mask]
        if len(px) > 20000:
            px = px[np.random.default_rng(0).choice(len(px), 20000, replace=False)]
        lab = srgb_to_lab(px)
        k = 3 if len(lab) > 300 else 1
        centers = lab[np.random.default_rng(1).choice(len(lab), k, replace=False)]
        for _ in range(12):
            lbl = ((lab[:, None, :] - centers[None]) ** 2).sum(-1).argmin(1)
            centers = np.stack([lab[lbl == i].mean(0) if (lbl == i).any() else centers[i] for i in range(k)])
        shares = {}
        for i in range(k):
            name = self.vocab.color_name(centers[i])
            shares[name] = shares.get(name, 0) + float((lbl == i).mean())
        return sorted(({"name": n, "share": round(s, 3)} for n, s in shares.items()), key=lambda c: -c["share"])

    def _top(self, probs, kind, multi=1):
        names = self.vocab.names(kind)
        vals, idx = probs.topk(min(multi, len(names)))
        return [(names[i], float(v)) for v, i in zip(vals.tolist(), idx.tolist()) if v >= TH.get(kind, 0.3)]

    def tag_one(self, img, post):
        import numpy as np
        from PIL import Image
        img = img.convert("RGB")
        arr = np.asarray(img)
        H, W = arr.shape[:2]
        full = self._embed_images([img])
        both = self.torch.cat([self.text["outfit_pos"], self.text["outfit_neg"]])
        p = (100.0 * full @ both.T).softmax(-1)[0]
        outfit_p = float(p[: len(self.text["outfit_pos"])].sum())

        seg = self._segment(img)
        clothing_frac = float(np.isin(seg, list(SEG_REGIONS)).mean())
        person_frac = float(np.isin(seg, list(PERSON_IDS)).mean())
        is_outfit = outfit_p >= TH["outfit"] and clothing_frac > 0.03 and person_frac > 0.005
        outfit_score = outfit_p * min(1.0, clothing_frac * 5)

        result = {"is_outfit": is_outfit, "outfit_score": outfit_score, "embedding": full[0].cpu().numpy(),
                  "garments": [], "image_tags": []}
        if not is_outfit:
            return result

        # ---- whole-look gender and Indian wear first: they narrow the garment choices ----
        text = " ".join([post.get("caption") or ""] + ["#" + h for h in (post.get("hashtags") or [])]).lower()
        gp = self._probs(full, "gender")[0]
        gender = self.vocab.names("gender")[int(gp.argmax())] if float(gp.max()) >= TH["gender"] else None
        ind = self._probs(full, "indian")[0]
        ind_names = self.vocab.names("indian")
        festive = any(w in text for w in FESTIVE_WORDS)
        indian_p = float(sum(ind[i] for i, n in enumerate(ind_names) if n))
        best_i = max((i for i, n in enumerate(ind_names) if n), key=lambda i: float(ind[i]))
        is_indian = indian_p >= (0.45 if festive else 0.7)
        excluded = set()
        if gender == "menswear":
            excluded |= WOMEN_ONLY
        elif gender == "womenswear":
            excluded |= MEN_ONLY
        if not is_indian:
            excluded |= INDIAN_ONLY

        # ---- garments ----
        regions = {}
        for cid, region in SEG_REGIONS.items():
            regions.setdefault(region, np.zeros_like(seg, dtype=bool))
            regions[region] |= seg == cid
        crops, metas = [], []
        for region, mask in regions.items():
            frac = float(mask.mean())
            if frac < MIN_AREA.get(region, 0.005):
                continue
            ys, xs = np.where(mask)
            y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
            pad = int(0.06 * max(y1 - y0, x1 - x0))
            y0, x0 = max(0, y0 - pad), max(0, x0 - pad)
            y1, x1 = min(H - 1, y1 + pad), min(W - 1, x1 + pad)
            masked = np.where(mask[..., None], arr, 255).astype("uint8")
            crops.append(Image.fromarray(masked[y0:y1 + 1, x0:x1 + 1]))
            metas.append({"region": region, "mask": mask, "frac": frac, "bbox": [int(x0), int(y0), int(x1), int(y1)]})
        if crops:
            cembs = self._embed_images(crops)
            type_names = self.vocab.names("garment")
            for meta, emb in zip(metas, cembs):
                region = meta["region"]
                allowed = [i for i, t in enumerate(self.vocab.types) if region in t["seg"] and t["name"] not in excluded]
                g = {"category": REGION_FALLBACK[region], "subtype": None, "bbox": meta["bbox"],
                     "mask_area": round(meta["frac"], 4), "embedding": emb.cpu().numpy(), "attrs": {"region": region},
                     "tags": []}
                if allowed:
                    pr = self._probs(emb[None], "garment", allowed)[0]
                    v, i = pr.max(0)
                    if float(v) >= TH["garment"]:
                        t = self.vocab.types[allowed[int(i)]]
                        g["subtype"], g["category"], g["confidence"] = t["name"], t["category"], float(v)
                        g["tags"].append(("garment", t["name"], float(v)))
                cols = self._colors(arr, meta["mask"])
                g["colors"] = cols
                g["primary_color"] = cols[0]["name"] if cols else None
                for c in cols:
                    if c is cols[0] or c["share"] >= 0.25:
                        g["tags"].append(("color", c["name"], c["share"]))
                for kind, regs in DETAIL_REGIONS.items():
                    if region not in regs:
                        continue
                    top = self._top(self._probs(emb[None], kind)[0], kind)
                    if top:
                        name, conf = top[0]
                        g["tags"].append((kind, name, conf))
                        g["attrs"][kind] = name
                        if kind == "pattern":
                            g["pattern"] = name
                        if kind == "fabric":
                            g["fabric"] = name
                result["garments"].append(g)

        # ---- whole outfit ----
        tags = result["image_tags"]
        if gender:
            tags.append(("gender", gender, float(gp.max()), "model"))
        for kind, multi in [("season", 1), ("style", 2), ("vibe", 2), ("palette", 1)]:
            tags += [(kind, n, c, "model") for n, c in self._top(self._probs(full, kind)[0], kind, multi)]
        occ_p = self._probs(full, "occasion")[0]
        occ_names = self.vocab.names("occasion")
        posted = post.get("posted_at")
        md = datetime.fromisoformat(posted).strftime("%m-%d") if posted else None
        for i, o in enumerate(self.vocab.occasions):
            pr = float(occ_p[i])
            if any(("#" + h) in text or h in text.replace("#", "") for h in o.get("hashtags", [])):
                tags.append(("occasion", o["name"], max(0.9, pr), "hashtag"))
            elif md and pr >= 0.05 and any(_in_window(md, a, b) for a, b in o.get("dates", [])):
                tags.append(("occasion", o["name"], pr, "date"))
            elif o.get("dates") and pr < 0.6:
                continue  # holiday tags (e.g. Halloween) need a hashtag, the date, or a very strong match
        for n, c in self._top(occ_p, "occasion", 2):
            if not any(t[1] == n for t in tags if t[0] == "occasion"):
                o = next(x for x in self.vocab.occasions if x["name"] == n)
                if not o.get("dates") or c >= 0.6:
                    tags.append(("occasion", n, c, "model"))
        base = self.text["accessory_base"]
        for i, name in enumerate(self.vocab.names("accessory")):
            pair = self.torch.cat([self.text["accessory"][i:i + 1], base])
            pa = float((100.0 * full @ pair.T).softmax(-1)[0, 0])
            if pa >= TH["accessory"]:
                tags.append(("accessory", name, pa, "model"))
        if is_indian:
            name = ind_names[best_i]
            if name in excluded:  # e.g. "lehenga skirt" on a menswear look: fall back to kurta
                name = "kurta" if gender == "menswear" else name
            tags.append(("garment", name, float(ind[best_i]), "model"))
            tags.append(("style", "traditional indian", indian_p, "model"))
        else:
            # Zero-shot style/occasion often says "traditional indian" / "sangeet" for anything dressy.
            tags[:] = [t for t in tags if not (t[0] == "style" and t[1] in ("traditional indian", "indo-western")
                                                 and t[3] == "model")]
            indian_occ = {"diwali", "holi", "navratri", "durga puja", "eid", "karva chauth", "raksha bandhan",
                          "ganesh chaturthi", "onam", "pooja", "haldi", "mehendi", "sangeet"}
            tags[:] = [t for t in tags if not (t[0] == "occasion" and t[1] in indian_occ and t[3] == "model")]
        return result

    def _save(self, row, res):
        sb = self.sb
        iid = row["id"]
        sb.table("garments").delete().eq("image_id", iid).execute()
        sb.table("image_tags").delete().eq("image_id", iid).neq("source", "manual").execute()
        best = {}
        def add(kind, name, conf, source, gid=None):
            tid = self.tag_ids.get((kind, name))
            if tid is None:
                return
            cur = best.get(tid)
            if cur is None or conf > cur["confidence"]:
                best[tid] = {"image_id": iid, "tag_id": tid, "garment_id": gid, "confidence": round(conf, 4),
                             "source": source}
        for g in res["garments"]:
            ins = sb.table("garments").insert({
                "image_id": iid, "category": g["category"], "subtype": g["subtype"],
                "primary_color": g["primary_color"], "colors": g["colors"], "pattern": g.get("pattern"),
                "fabric": g.get("fabric"), "attrs": g["attrs"], "bbox": g["bbox"], "mask_area": g["mask_area"],
                "confidence": g.get("confidence"), "embedding": vec_str(g["embedding"]),
            }).execute().data[0]
            for kind, name, conf in g["tags"]:
                add(kind, name, conf, "model", ins["id"])
        for kind, name, conf, source in res["image_tags"]:
            add(kind, name, conf, source)
        manual = {r["tag_id"] for r in sb.table("image_tags").select("tag_id").eq("image_id", iid).execute().data}
        rows = [r for t, r in best.items() if t not in manual]
        if rows:
            sb.table("image_tags").insert(rows).execute()
        sb.table("images").update({
            "is_outfit": res["is_outfit"], "outfit_score": round(res["outfit_score"], 4),
            "embedding": vec_str(res["embedding"]), "tagged_at": datetime.now(timezone.utc).isoformat(),
            "model_version": MODEL_VERSION,
        }).eq("id", iid).execute()

    @modal.method()
    def tag_pending(self, max_images: int = 5000, retag: bool = False) -> int:
        from PIL import Image
        done = 0
        while done < max_images:
            q = self.sb.table("images").select("id,storage_path,post_id,source,posts(caption,hashtags,posted_at)")
            q = q.is_("tagged_at", "null") if not retag else q.neq("model_version", MODEL_VERSION)
            batch = q.order("created_at").limit(32).execute().data
            if not batch:
                break
            for row in batch:
                try:
                    data = self.sb.storage.from_("outfits").download(row["storage_path"])
                    res = self.tag_one(Image.open(io.BytesIO(data)), row.get("posts") or {})
                    self._save(row, res)
                except Exception as e:  # noqa: BLE001
                    print("tag failed", row["id"], repr(e))
                    self.sb.table("images").update({"tagged_at": datetime.now(timezone.utc).isoformat(),
                                                    "is_outfit": False, "model_version": "error"}).eq("id", row["id"]).execute()
                done += 1
            print(f"tagged {done}")
        self._prune_video_frames()
        self.sb.rpc("refresh_influencer_status", {}).execute()
        return done

    def _prune_video_frames(self, keep: int = 3):
        rows = (self.sb.table("images").select("id,post_id,storage_path,thumb_path,outfit_score")
                .eq("source", "video_frame").not_.is_("tagged_at", "null").execute().data)
        by_post = {}
        for r in rows:
            by_post.setdefault(r["post_id"], []).append(r)
        drop = []
        for frames in by_post.values():
            frames.sort(key=lambda r: -(r["outfit_score"] or 0))
            drop += frames[keep:]
        if drop:
            self.sb.storage.from_("outfits").remove([p for r in drop for p in (r["storage_path"], r["thumb_path"])])
            self.sb.table("images").delete().in_("id", [r["id"] for r in drop]).execute()
            print(f"pruned {len(drop)} extra video frames")


def _in_window(md: str, a: str, b: str) -> bool:
    return a <= md <= b if a <= b else (md >= a or md <= b)


# ---------- light CPU web endpoints: search embedding + trigger ----------
@app.cls(cpu=2, memory=2048, secrets=[secret], scaledown_window=300)
class Api:
    @modal.enter()
    def load(self):
        import torch
        from transformers import CLIPModel, CLIPProcessor
        self.torch = torch
        self.clip = CLIPModel.from_pretrained(CLIP_ID).eval()
        self.proc = CLIPProcessor.from_pretrained(CLIP_ID)

    @modal.asgi_app()
    def web(self):
        from fastapi import FastAPI, Header, HTTPException
        from pydantic import BaseModel

        api = FastAPI()

        def check(auth: str | None):
            if auth != f"Bearer {os.environ['FITCHECK_API_TOKEN']}":
                raise HTTPException(401, "bad token")

        class Q(BaseModel):
            q: str

        @api.post("/embed_text")
        def embed_text(body: Q, authorization: str | None = Header(None)):
            check(authorization)
            with self.torch.no_grad():
                inp = self.proc(text=[body.q], return_tensors="pt", padding=True, truncation=True)
                e = self.clip.get_text_features(**inp)
                e = e / e.norm(dim=-1, keepdim=True)
            return {"embedding": [round(float(x), 5) for x in e[0]]}

        @api.post("/trigger")
        def trigger(authorization: str | None = Header(None)):
            check(authorization)
            Tagger().tag_pending.spawn()
            return {"ok": True}

        @api.get("/health")
        def health():
            return {"ok": True}

        return api


@app.function(schedule=modal.Cron("0 */6 * * *"), secrets=[secret])
def sweep():
    """Every 6 hours: start the GPU tagger only if something is waiting."""
    from supabase import create_client
    sb = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
    if sb.table("images").select("id").is_("tagged_at", "null").limit(1).execute().data:
        Tagger().tag_pending.spawn()


@app.local_entrypoint()
def main(retag: bool = False):
    print("tagged", Tagger().tag_pending.remote(retag=retag))
