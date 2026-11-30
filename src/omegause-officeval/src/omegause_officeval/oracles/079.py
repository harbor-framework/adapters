#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for translating 第二课时课件.pptx into Mongolian.

Template / task ambiguity notes:
1. Horizontal left-to-right slide textboxes and chemical nomenclature require standard
   Cyrillic Mongolian (Монгол кирилл бичиг) rather than vertical Hudum script, while
   keeping the template's Microsoft YaHei (微软雅黑) latin/ea font definitions intact.
2. Chemical formulas, element symbols, carbon-chain numbering, isomer locants, arrows,
   slide numbers (Aptos), and all shape geometries/styles are preserved verbatim.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Pt

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
MSYH = ("微软雅黑", "Microsoft YaHei")

TRANSLATIONS = {
    1: {
        "Text 3": "II бүлэг · I зүйл",
        "Text 4": ["Алканы нэршил", "ба араг яс таних"],
        "Text 5": "Радикалаас эхлэн энгийн ба системчилсэн нэршил, изомер бичихийг эзэмшинэ.",
        "Text 7": "Радикал",
        "Text 9": "Гол хэлхээ",
        "Text 11": "Дугаар",
        "Text 13": "Нэршил",
        "Text 15": "Изомер",
        "Text 16": "Чиглэл: Ойлголт → Дүрэм → Бичих дадлага → Бататгал",
        "Text 18": "Холбоос: Алканы нэршилд орно; Дараагийн алхам: Халагч бүлгийг танина",
    },
    2: {
        "Text 3": "Ойлголт 01",
        "Text 4": "Алканаас алкил: нэг устөрөгч хасах",
        "Text 5": "Энэ хуудас нөхөх агуулгыг товч илэрхийллээр сольж, эхний хуудасны ойлголтыг үргэлжлүүлнэ.",
        "Text 8": "Радикалын ойлголт",
        "Text 9": "Нүүрсустөрөгчийн молекулаас нэг устөрөгчийн атом салсны дараах саармаг хэсгийг —R гэж бичнэ. Зураас нь ковалент холбоо үүсгэх чөлөөт байрлалыг заана.",
        "Text 11": "Алкилийн ерөнхий томьёо",
        "Text 12": "Ханасан задгай хэлхээт алкилийг —CnH2n+1 гэж илэрхийлнэ, жишээ нь метил, этил, пропил.",
        "Text 14": "Метил",
        "Text 17": "Этил",
        "Text 20": "n-пропил",
        "Text 23": "Изопропил",
        "Text 26": "Холбоос: Алкил нь нэршлийн халагч бүлгийн эх үүсвэр болно",
        "Text 27": "Дараагийн алхам: Энгийн нэршил нүүрстөрөгчийн тооноос хэрхэн эхлэхийг үзнэ",
    },
    3: {
        "Text 3": "Дүрэм 02",
        "Text 4": 'Энгийн нэр: C тоол, «-ан» залга',
        "Text 5": "Энэ хуудас хэсэг таних агуулгыг үргэлжлүүлж, алканыг нүүрстөрөгчийн атомын тоогоор суурьлан нэрлэнэ.",
        "Text 8": "C-ийн тоо",
        "Text 30": "Нэр",
        "Text 32": "Метан", "Text 34": "Этан", "Text 36": "Пропан", "Text 38": "Бутан", "Text 40": "Пентан",
        "Text 42": "Гексан", "Text 44": "Гептан", "Text 46": "Октан", "Text 48": "Нонан", "Text 50": "Декан",
        "Text 52": "Арав хүртэлх нүүрстөрөгч",
        "Text 53": 'Нүүрстөрөгчийн тоог мет-, эт-, проп-, бут- гэх үндсээр илэрхийлж "-ан" залгавар нэмнэ.',
        "Text 55": "Арваас олон нүүрстөрөгч",
        "Text 56": 'Нүүрстөрөгчийн тоог олон улсын тоон угтвараар нэрлэнэ, жишээ нь "додекан".',
        "Text 58": "Дараагийн хуудастай холбох",
        "Text 59": "Молекулын томьёо ижил боловч хэлхээ өөр бол n-, изо-, нео- бүтцийг ялгана.",
        "Text 61": "Холбоос: Алканы нэр нүүрстөрөгчийн атомын тооноос үүснэ",
        "Text 62": "Дараагийн алхам: Атомын тоо ижил ч өөр бүтэцтэй үед нэмэлт ялгалт хэрэгтэй",
    },
    4: {
        "Text 3": "Ажиглалт 03",
        "Text 4": "Ижил томьёо, өөр араг яс",
        "Text 5": "Энгийн нэршлийг үргэлжлүүлэн C5H12 молекулын гурван түгээмэл нүүрстөрөгчийн хэлхээг харуулна.",
        "Text 8": "Шулуун хэлхээ",
        "Text 9": "Бүх нүүрстөрөгч тасралтгүй цуваа үүсгэнэ: n-пентан.",
        "Text 20": "Нэг салбар хэлхээ",
        "Text 21": "Гол хэлхээнд нэг метил бүлэгтэй бүтэц: изопентан.",
        "Text 32": "Төвийн салбарлалт",
        "Text 33": "Төвийн атом дөрвөн метилтэй холбогдоно: неопентан.",
        "Text 44": "Холбоос: Энгийн нэршлээр цөөн тооны изомерийг ялгаж болно",
        "Text 45": "Дараагийн алхам: Бүтэц нарийсах үед системчилсэн нэршилд шилжинэ",
    },
    5: {
        "Text 3": "Дүрэм 04",
        "Text 4": "Системчилсэн 1-р алхам: гол хэлхээ",
        "Text 5": "Өмнөх хуудсанд хэлхээний ялгааг харсан бол эндээс нарийн бүтцийг системчилсэн дүрмээр нэрлэнэ.",
        "Text 8": "Урт",
        "Text 9": "Хамгийн олон нүүрстөрөгчийн атом агуулсан тасралтгүй хэлхээг гол хэлхээгээр сонгоно.",
        "Text 11": "Олон",
        "Text 12": "Хамгийн урт хэлхээ хэд хэд байвал илүү олон халагч бүлэгтэй хэлхээг сонгоно.",
        "Text 14": "Үр дүн",
        "Text 15": "Гол хэлхээний нэрийг атомын тоогоор тогтоож, салбарыг халагчаар өмнө нь бичнэ.",
        "Text 16": "Гол хэлхээ бол нэршлийн цөм",
        "Text 18": "Холбоос: Изомерүүдийг ялгахад системчилсэн дүрэм шаардлагатай",
        "Text 19": "Дараагийн алхам: Гол хэлхээг сонгосны дараа дугаарлах чиглэлийг тогтооно",
    },
    6: {
        "Text 3": "Дүрэм 05",
        "Text 4": "2-р алхам: салбарт ойроос дугаарлах",
        "Text 5": "Гол хэлхээ сонгосны дараа аль үзүүрээс эхлэн дугаарлах асуудлыг энд шийдвэрлэнэ.",
        "Text 8": "Гол шалгуур",
        "Text 9": [
            "Халагч бүлэгт илүү ойр үзүүрээс эхлэн дугаарлаж, салбарт бага дугаар олгоно.",
            "Дугаарлалт нь дур зоргоор бус, нэрийг тодорхой бөгөөд цор ганц болгох зорилготой.",
        ],
        "Text 32": "Ойр үзүүрээс дугаарлах: салбарын дугаар бага байна",
        "Text 34": "Холбоос: Гол хэлхээ нэгэнт тодорхой болсон",
        "Text 35": "Дараагийн алхам: Хоёр үзүүрээс ижил зайд байвал салбарын бүтцийг харьцуулна",
    },
    7: {
        "Text 3": "Дүрэм 06",
        "Text 4": "Ижил зайд энгийн салаанаас эхэл",
        "Text 5": "Салбарт ойр байх дүрмийг үргэлжлүүлэн зүүн ба баруун зай тэнцүү онцгой тохиолдлыг авч үзнэ.",
        "Text 8": "Шалгах дараалал",
        "Text 9": [
            "1. Халагчийн зай ижил эсэхийг эхэлж шалгана",
            "2. Зай ижил бол салбарын бүтцийг харьцуулна",
            "3. Энгийн салбарт бага дугаар олгоно",
            "4. Үүний дараа бүтэн нэрийг бичнэ",
        ],
        "Text 11": "Хичээлийн тайлбар",
        "Text 12": [
            "Метил нь этилээс илүү энгийн; хоёр талаас зай ижил бол метилтэй үзүүрээс эхэлж дугаарлана.",
            "Ингэснээр системчилсэн нэршлийн дараалалд нийцнэ.",
        ],
        "Text 15": "Холбоос: Дугаарлалт салбар хэлхээнд ойр талаас эхэлнэ",
        "Text 16": "Дараагийн алхам: Олон салбартай үед дугаарын нийлбэрийг харьцуулна",
    },
    8: {
        "Text 3": "Дүрэм 07",
        "Text 4": "Олон салаа: бага дугаарын багц",
        "Text 5": "Дугаарлах дүрмийг үргэлжлүүлж, дугаарын нийлбэр бага байх зарчмаар нэршлийн салаа утгаас сэргийлнэ.",
        "Text 8": "Чиглэл A",
        "Text 9": ["Салбарын дугаарууд: 2, 3, 5", "Нийлбэр бага тул тэргүүнд сонгоно."],
        "Text 11": "Чиглэл B",
        "Text 12": ["Салбарын дугаарууд: 2, 4, 5", "Нийлбэр их тул сонгохгүй."],
        "Text 14": "Цээжлэх томьёо",
        "Text 15": ["Ойр → Энгийн → Бага", "Эхлээд ойр тал, дараа нь энгийн салбар, эцэст нь дугаарын багцыг харьцуулна."],
        "Text 17": "Холбоос: Ижил зайн асуудлыг шийдвэрлэсэн",
        "Text 18": "Дараагийн алхам: Байрлал, салбар, гол хэлхээг нэгтгэн нэр бичнэ",
    },
    9: {
        "Text 3": "Дүрэм 08",
        "Text 4": "Нэр: байр, тоо, салаа, хэлхээ",
        "Text 5": "Өмнөх гурван алхмыг нэгтгэн бүтэн нэр бичих нэгдсэн загварт оруулна.",
        "Text 8": "Бичих дараалал",
        "Text 9": [
            "Байрлалын дугаарыг салбарын нэрийн өмнө бичнэ;",
            "Ижил салбарыг нэгтгэж ди-, три- угтвараар тоог заана;",
            "Олон дугаарыг таслалаар тусгаарлана;",
            "Дугаар ба нэрийн хооронд зураас тавина.",
        ],
        "Text 11": "Нэгтгэх загвар",
        "Text 12": [
            "Дугаар-салбарын нэр + гол хэлхээ",
            "Өөр салбарууд байвал энгийнийг өмнө, нарийнийг дараа бичнэ.",
            "Нэрнээс цор ганц бүтэц сэргээгдэх ёстой.",
        ],
        "Text 15": "Холбоос: Системчилсэн нэршлийн дүрэм дууссан",
        "Text 16": "Дараагийн алхам: Нэршлийн логикоор урвуулан изомерүүдийг бичнэ",
    },
    10: {
        "Text 3": "Арга 09",
        "Text 4": "Изомер: урт хэлхээг эхэлж зур",
        "Text 5": 'Энэ хуудсаас нэршлээс бичих рүү шилжиж, "хасах—шилжүүлэх—давхардлыг арилгах" аргыг хэрэглэнэ.',
        "Text 8": "C6H14 молекул дээр дадлага хийх",
        "Text 9": [
            "1-р алхам: Зургаан нүүрстөрөгч дараалсан шулуун хэлхээг эхэлж бичнэ.",
            "2-р алхам: Гол хэлхээнээс нэг атом салгаж, метил болгон өөр байрлалд тавина.",
            "3-р алхам: Зүүн ба баруун тэгш хэмийг анхаарч, давхардсан бүтцийг хасна.",
        ],
        "Text 21": "Шулуун хэлхээ эхэнд",
        "Text 23": "Холбоос: Нэршлийн дүрмийг нэгэнт эзэмшсэн",
        "Text 24": "Дараагийн алхам: Нэг нүүрстөрөгч хасаад салбарын байрлалыг шилжүүлнэ",
    },
    11: {
        "Text 3": "Арга 10",
        "Text 4": "Салааг зөөж давхардлыг хас",
        "Text 5": "Өмнөх шулуун хэлхээг үргэлжлүүлж, гол хэлхээнээс хоёр нүүрстөрөгч салгах тохиолдлыг авч үзнэ.",
        "Text 8": "Нэг этил бүлэг",
        "Text 9": "Хоёр нүүрстөрөгч салгаж этил үүсгэвэл буцаан залгах үед илүү урт гол хэлхээ үүсэхгүйг шалгана.",
        "Text 11": "Хоёр метил бүлэг",
        "Text 12": "Хоёр метилийг ижил, зэргэлдээ эсвэл алгассан атом дээр байрлуулж үзээд тэгш хэмээр давхардлыг хасна.",
        "Text 14": "Бичих зарчим",
        "Text 15": "Салгасан атомын тоо үлдсэн гол хэлхээний тооноос хэтрэхгүй; бүтэц бүрт гол хэлхээ хамгийн урт хэвээр эсэхийг шалгана.",
        "Text 17": "Холбоос: Шулуун ба нэг салбарт хэлхээг авч үзсэн",
        "Text 18": "Дараагийн алхам: Устөрөгч гүйцээж хураангуй бүтцийн томьёо гаргана",
    },
    12: {
        "Text 3": "Дүгнэлт 11",
        "Text 4": "Устөрөгч нөхөх: IV валент",
        "Text 5": "Салбар шилжүүлэх алхмыг гүйцээж, бүтцийн томьёоны жагсаалтыг гарган шалгана.",
        "Text 8": "Устөрөгч нэмэх дүрэм",
        "Text 9": "Нүүрстөрөгчийн атом дөрвөн ковалент холбоо үүсгэнэ. Араг ясыг зурсны дараа атом бүрийн холбооны тоонд тааруулан устөрөгч нэмж хураангуй томьёо бичнэ.",
        "Text 11": "C6H14-ийн таван араг яс",
        "Text 12": ["n-гексан", "2-метилпентан", "3-метилпентан", "2,2-диметилбутан", "2,3-диметилбутан"],
        "Text 14": "Холбоос: Бүтэц бичих алхам бүрэн дууссан",
        "Text 15": "Дараагийн алхам: Дасгалаар нэршил ба изомерийн ялгалтыг шалгана",
    },
    13: {
        "Text 3": "Дасгал 12",
        "Text 4": "Дасгал: ялгалтаас нэршилд",
        "Text 5": "Сүүлийн хуудас өмнөх дүрмүүдийг нэгтгэж, бодлогоор гол хэлхээ, дугаарлалт, изомер бичихийг бататгана.",
        "Text 8": "Даалгавар A",
        "Text 9": "Гол хэлхээндээ дөрвөн нүүрстөрөгчтэй, нийт зургаан нүүрстөрөгчтэй задгай хэлхээт алкан хэдэн янзын араг ястай вэ?",
        "Text 11": "Даалгавар B",
        "Text 12": "Задгай хэлхээт нэгэн алканы харьцангуй молекул масс ойролцоогоор 100 бөгөөд молекулдаа гурван метил бүлэгтэй. Нөхцөлийг хангах хураангуй бүтцийн томьёог бичиж, системчилсэн нэршлээр нэрлэнэ үү.",
        "Text 14": "Бодох санамж",
        "Text 15": "Эхлээд ерөнхий томьёогоор нүүрстөрөгчийн тоог олж, дараа нь урт гол хэлхээг тогтоон, эцэст нь метилийн тоо ба дугаарлалтыг шалгана.",
        "Text 16": "Дүгнэлт: Алкил таних → Гол хэлхээ сонгох → Зөв дугаарлах → Нэр бичих → Изомер шалгах",
        "Text 18": "Холбоос: Бүх хичээлийн мэдлэгийг нэгтгэсэн",
        "Text 19": 'Дараагийн алхам: Даалгавар хийхийн өмнө "ойр, энгийн, бага" дүрмийг нягтална',
    },
}


def set_para_text(p, text, slide_no, name):
    runs = [r for r in p.runs if r.text]
    tpl = next((r for r in runs if any("\u4e00" <= ch <= "\u9fff" for ch in r.text)), runs[0] if runs else None)
    if tpl is None:
        tpl = p.add_run()
    for child in list(p._p):
        if child.tag in (A_NS + "r", A_NS + "br") and child is not tpl._r:
            p._p.remove(child)
    tpl.text = text
    rpr = tpl._r.get_or_add_rPr()
    rpr.set("lang", "mn-MN")
    nl = rpr.find(A_NS + "latin")
    if nl is None or nl.get("typeface") not in MSYH:
        tpl.font.name = "微软雅黑"
        nl = rpr.find(A_NS + "latin")
    ne = rpr.find(A_NS + "ea")
    if ne is None:
        nl.addnext(etree.Element(A_NS + "ea", typeface="微软雅黑"))
    elif ne.get("typeface") not in MSYH:
        ne.set("typeface", "微软雅黑")
    if (slide_no, name) == (5, "Text 16"):
        tpl.font.size, tpl.font.bold, tpl.font.color.rgb = Pt(14), True, RGBColor(0x0B, 0x59, 0x65)
    elif slide_no == 4 and name in ("Text 9", "Text 21", "Text 33"):
        if tpl.font.size is None:
            tpl.font.size = Pt(13.5)
        if rpr.find(A_NS + "solidFill") is None:
            tpl.font.color.rgb = RGBColor(0x22, 0x31, 0x3F)


def update_shape(sh, target, slide_no):
    tf = sh.text_frame
    all_ps = list(tf.paragraphs)
    while len(all_ps) > 1 and not all_ps[-1].text.strip():
        tf._txBody.remove(all_ps.pop()._p)
    ps = [p for p in all_ps if p.text.strip()] or all_ps[:1]
    items = [target] if isinstance(target, str) else list(target)
    if len(ps) == 1:
        sep = "\n" if (slide_no, sh.name) in ((7, "Text 9"), (12, "Text 12")) else " "
        if "\n" in sep and len(items) > 1:
            set_para_text(ps[0], items[0], slide_no, sh.name)
            for item in items[1:]:
                np_el = etree.SubElement(tf._txBody, A_NS + "p")
                for p_obj in tf.paragraphs:
                    if p_obj._p is np_el:
                        if ps[0].runs and ps[0].runs[0]._r.find(A_NS + "rPr") is not None:
                            r = p_obj.add_run()
                            r._r.insert(0, etree.fromstring(etree.tostring(ps[0].runs[0]._r.find(A_NS + "rPr"))))
                        set_para_text(p_obj, item, slide_no, sh.name)
                        break
        else:
            set_para_text(ps[0], sep.join(items), slide_no, sh.name)
    elif len(ps) <= len(items):
        for idx, p in enumerate(ps[:-1]):
            set_para_text(p, items[idx], slide_no, sh.name)
        set_para_text(ps[-1], " ".join(items[len(ps) - 1:]), slide_no, sh.name)
    else:
        for idx, item in enumerate(items):
            set_para_text(ps[idx], item, slide_no, sh.name)
        for extra in ps[len(items):]:
            tf._txBody.remove(extra._p)


def refresh_thumbnail_if_present(pptx_path):
    with zipfile.ZipFile(pptx_path, "r") as zf:
        if "docProps/thumbnail.jpeg" not in zf.namelist():
            return
    soffice, pdftoppm = shutil.which("soffice"), shutil.which("pdftoppm")
    if not (soffice and pdftoppm):
        return
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, pptx_path], check=True)
        pdfs = [f for f in os.listdir(tmp) if f.endswith(".pdf")]
        if not pdfs:
            return
        thumb_base = os.path.join(tmp, "thumb")
        subprocess.run([pdftoppm, "-jpeg", "-f", "1", "-l", "1", "-singlefile", os.path.join(tmp, pdfs[0]), thumb_base], check=True)
        jpg = thumb_base + ".jpg"
        if os.path.isfile(jpg):
            tmp_zip = os.path.join(tmp, "out.pptx")
            with zipfile.ZipFile(pptx_path, "r") as zin, zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = open(jpg, "rb").read() if item.filename == "docProps/thumbnail.jpeg" else zin.read(item.filename)
                    zout.writestr(item, data)
            shutil.move(tmp_zip, pptx_path)


def main():
    in_arg = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_arg = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    if os.path.isfile(in_arg):
        src_pptx = in_arg
    else:
        pref = os.path.join(in_arg, "第二课时课件.pptx")
        cands = sorted(f for f in os.listdir(in_arg) if f.lower().endswith(".pptx") and not f.startswith("~$"))
        src_pptx = pref if os.path.isfile(pref) else os.path.join(in_arg, cands[0])
    if out_arg.lower().endswith(".pptx"):
        os.makedirs(os.path.dirname(os.path.abspath(out_arg)), exist_ok=True)
        dst_pptx = out_arg
    else:
        os.makedirs(out_arg, exist_ok=True)
        dst_pptx = os.path.join(out_arg, os.path.basename(src_pptx))

    prs = Presentation(src_pptx)
    for slide_no, slide in enumerate(prs.slides, 1):
        smap = TRANSLATIONS.get(slide_no, {})
        for sh in slide.shapes:
            if sh.name in smap and sh.has_text_frame:
                update_shape(sh, smap[sh.name], slide_no)
    prs.save(dst_pptx)
    refresh_thumbnail_if_present(dst_pptx)


if __name__ == "__main__":
    main()
