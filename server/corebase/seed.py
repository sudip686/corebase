"""First-start seeding: admin user and (optionally) a small demo configuration."""
from __future__ import annotations

import logging

from .db import Session, dumps, new_id, now
from .security import hash_password

log = logging.getLogger(__name__)


GRIDS = [
    ("WGS 84", "EPSG:4326", "+proj=longlat +datum=WGS84 +no_defs", 1),
    ("WGS 84 / UTM zone 37S", "EPSG:32737", "+proj=utm +zone=37 +south +datum=WGS84 +units=m +no_defs", 0),
    ("Arc 1960 / UTM zone 37S", "EPSG:21037", "+proj=utm +zone=37 +south +ellps=clrk80 +towgs84=-160,-6,-302,0,0,0,0 +units=m +no_defs", 0),
    ("GDA2020 / MGA zone 50", "EPSG:7850", "+proj=utm +zone=50 +south +ellps=GRS80 +units=m +no_defs", 0),
]


def seed(db: Session, cfg: dict) -> None:
    if not db.one("SELECT id FROM users LIMIT 1"):
        pw = cfg.get("ADMIN_PASSWORD") or ""
        if len(pw) < 8 or not (cfg.get("ADMIN_EMAIL") or "").strip():
            raise RuntimeError("Set ADMIN_EMAIL and ADMIN_PASSWORD (at least 8 characters) to create the first administrator.")
        db.insert("users", {"id": new_id(), "email": cfg["ADMIN_EMAIL"].lower().strip(),
                            "name": cfg["ADMIN_NAME"], "password_hash": hash_password(cfg["ADMIN_PASSWORD"]),
                            "is_admin": 1, "user_type": "user", "active": 1, "created_at": now()})
        log.info("Seeded admin user %s", cfg["ADMIN_EMAIL"])
    if not db.one("SELECT id FROM grids LIMIT 1"):
        for name, code, proj4, geo in GRIDS:
            db.insert("grids", {"id": new_id(), "name": name, "code": code, "proj4": proj4, "geographic": geo, "created_at": now()})
    if cfg.get("DEMO_DATA") and not db.one("SELECT id FROM analytes LIMIT 1"):
        seed_sampling(db)
    if cfg.get("DEMO_DATA") and not db.one("SELECT id FROM activities LIMIT 1"):
        seed_demo(db)
        log.info("Seeded demo configuration")


def _list(db: Session, name: str, category: str, values: list[tuple[str, str, str]]) -> str:
    lid = new_id()
    t = now()
    db.insert("lists", {"id": lid, "name": name, "description": "", "category": category,
                        "created_at": t, "updated_at": t})
    for i, (v, d, c) in enumerate(values):
        db.insert("list_values", {"id": new_id(), "list_id": lid, "value": v, "description": d,
                                  "colour": c, "active": 1, "sort": i})
    return lid


def seed_demo(db: Session) -> None:
    t = now()
    rock = _list(db, "Demo Rock Type", "Lithology", [
        ("BAS", "Basalt", "#2F4F4F"), ("GRN", "Granite", "#F4A460"), ("CHT", "Chert", "#8FBC8F"),
        ("BIF", "Banded Iron Formation", "#8B0000"), ("SST", "Sandstone", "#DEB887")])
    htype = _list(db, "Demo Hole Type", "Header", [("DD", "Diamond Drill", ""), ("RC", "Reverse Circulation", "")])
    weather = _list(db, "Demo Weathering", "Lithology", [
        ("FR", "Fresh", ""), ("SW", "Slightly weathered", ""), ("MW", "Moderately weathered", ""),
        ("HW", "Highly weathered", "")])
    logged_by = _list(db, "Demo Geologist", "Header", [("GEO1", "Geologist One", ""), ("GEO2", "Geologist Two", "")])

    fields = [
        {"id": new_id(), "name": "Prospect_Name", "type": "text", "required": True, "section": ""},
        {"id": new_id(), "name": "Hole type", "type": "list", "list_id": htype, "required": True, "section": "Section"},
        {"id": new_id(), "name": "Planned depth", "type": "numeric", "min": 0, "max": 3000, "section": "Section"},
        {"id": new_id(), "name": "Actual Depth", "type": "numeric", "min": 0, "max": 3000, "section": "Section"},
        {"id": new_id(), "name": "Bore Hole Dip", "type": "numeric", "min": -90, "max": 90, "required": True, "section": "Section"},
        {"id": new_id(), "name": "Bore Hole Azimuth", "type": "numeric", "min": 0, "max": 360, "required": True, "section": "Section"},
        {"id": new_id(), "name": "Start Date", "type": "date", "required": True, "section": "Dates"},
        {"id": new_id(), "name": "Completion Date", "type": "date", "section": "Dates"},
        {"id": new_id(), "name": "Litho Logged By", "type": "list", "list_id": logged_by, "required": True, "section": "Dates"},
        {"id": new_id(), "name": "Drill Site Photo", "type": "file", "section": "Dates"},
        {"id": new_id(), "name": "Abandoned", "type": "checkbox", "section": "Status"},
    ]
    hid = new_id()
    db.insert("headers", {"id": hid, "name": "Demo Drilling Header", "category": "Header", "description": "",
                          "fields": dumps(fields), "created_at": t, "updated_at": t})
    litho_cols = [
        {"id": new_id(), "name": "Lithology", "type": "list", "list_id": rock, "required": True},
        {"id": new_id(), "name": "Colour", "type": "text"},
        {"id": new_id(), "name": "Weathering", "type": "list", "list_id": weather},
        {"id": new_id(), "name": "Comments", "type": "text"},
    ]
    litho = new_id()
    db.insert("table_defs", {"id": litho, "name": "Lithostructural Log", "label": "Lithostructural Log",
                             "category": "Geology", "description": "", "rule_type": "interval",
                             "special_type": "lithology", "allow_gaps": 0, "allow_overlaps": 0,
                             "allow_duplicates": 0, "overlap_policy": "error", "columns": dumps(litho_cols),
                             "created_at": t, "updated_at": t})
    stype = _list(db, "Sample Types", "Sampling", [("ORIG", "Original", ""), ("FDUP", "Field duplicate", ""),
                                                   ("STD", "Standard (CRM)", ""), ("BLK", "Blank", "")])
    samp_cols = [
        {"id": new_id(), "name": "Sample Number", "type": "text", "required": True},
        {"id": new_id(), "name": "Sample Type", "type": "list", "list_id": stype},
        {"id": new_id(), "name": "CRM Code", "type": "text"},
        {"id": new_id(), "name": "Parent Sample", "type": "text"},
        {"id": new_id(), "name": "Sample Weight", "type": "numeric", "min": 0},
        {"id": new_id(), "name": "Bag Number", "type": "text"},
    ]
    samples = new_id()
    db.insert("table_defs", {"id": samples, "name": "Sample Details", "label": "Sample Details",
                             "category": "Sampling", "description": "", "rule_type": "interval",
                             "special_type": "samples", "allow_gaps": 1, "allow_overlaps": 0,
                             "allow_duplicates": 0, "overlap_policy": "error", "columns": dumps(samp_cols),
                             "created_at": t, "updated_at": t})
    method = _list(db, "Demo Survey Method", "Survey", [("GYRO", "Gyroscope", ""), ("SS", "Single shot", ""),
                                                         ("MS", "Multishot", ""), ("PLAN", "Planned", "")])
    surv_cols = [
        {"id": new_id(), "name": "Dip", "type": "numeric", "min": -90, "max": 90, "required": True},
        {"id": new_id(), "name": "Azimuth", "type": "numeric", "min": 0, "max": 360, "required": True},
        {"id": new_id(), "name": "Survey Method", "type": "list", "list_id": method},
    ]
    survey = new_id()
    db.insert("table_defs", {"id": survey, "name": "Downhole Survey", "label": "Downhole Survey",
                             "category": "Survey", "description": "", "rule_type": "depth",
                             "special_type": "survey", "allow_gaps": 1, "allow_overlaps": 0,
                             "allow_duplicates": 0, "overlap_policy": "error", "columns": dumps(surv_cols),
                             "created_at": t, "updated_at": t})
    aid = new_id()
    db.insert("activities", {"id": aid, "name": "Demo Drilling Program", "category": "Exploration",
                             "description": "", "type": "drillhole", "target_depth": "", "header_id": hid,
                             "table_ids": dumps([litho, samples, survey]), "auto_increment": 1, "prefix": "MX",
                             "next_number": 0, "negative_dip_down": 1, "created_at": t, "updated_at": t})
    pid = new_id()
    db.insert("projects", {"id": pid, "name": "Demo Project", "description": "Sample project created on first start",
                           "location": "", "created_by": None, "created_at": t, "updated_at": t})
    db.insert("project_activities", {"project_id": pid, "activity_id": aid})


def seed_sampling(db: Session) -> None:
    t = now()
    au, cu = new_id(), new_id()
    db.insert("analytes", {"id": au, "code": "Au", "name": "Gold", "unit": "ppm", "lower_dl": "0.005", "upper_dl": "100", "created_at": t})
    db.insert("analytes", {"id": cu, "code": "Cu", "name": "Copper", "unit": "ppm", "lower_dl": "1", "upper_dl": "10000", "created_at": t})
    prep, fa, icp = new_id(), new_id(), new_id()
    db.insert("lab_services", {"id": prep, "code": "PREP-31", "laboratory": "Demo Lab", "service_type": "prep",
                               "description": "Crush 70% <2mm, pulverise 85% <75um", "analyte_ids": "[]", "created_at": t})
    db.insert("lab_services", {"id": fa, "code": "Au-AA24", "laboratory": "Demo Lab", "service_type": "analysis",
                               "description": "Fire assay, AAS finish, 50 g", "analyte_ids": dumps([au]), "created_at": t})
    db.insert("lab_services", {"id": icp, "code": "ME-ICP41", "laboratory": "Demo Lab", "service_type": "analysis",
                               "description": "Aqua regia ICP-AES", "analyte_ids": dumps([cu]), "created_at": t})
    db.insert("crms", {"id": new_id(), "code": "OREAS-500", "kind": "standard", "supplier": "Demo CRM supplier",
                       "certified": dumps({au: {"expected": "1.0", "sd": "0.05"}, cu: {"expected": "500", "sd": "20"}}), "created_at": t})
    db.insert("crms", {"id": new_id(), "code": "BLANK-1", "kind": "blank", "supplier": "Demo CRM supplier",
                       "certified": "{}", "created_at": t})
    prio = _list(db, "Dispatch Priority", "Dispatch", [("STD", "Standard", ""), ("RUSH", "Rush", "")])
    dh = new_id()
    db.insert("headers", {"id": dh, "name": "Demo Dispatch Header", "category": "Dispatch", "description": "Lab submittal details",
                          "fields": dumps([{"id": new_id(), "name": "Client Contact", "type": "text", "required": True, "section": ""},
                                           {"id": new_id(), "name": "Priority", "type": "list", "list_id": prio, "required": True, "section": ""},
                                           {"id": new_id(), "name": "Instructions", "type": "text", "section": ""},
                                           {"id": new_id(), "name": "Ship Date", "type": "date", "section": ""}]),
                          "created_at": t, "updated_at": t})
    db.insert("workflows", {"id": new_id(), "name": "Demo Gold + Copper", "description": "Prep, fire assay Au, ICP Cu",
                            "service_ids": dumps([prep, fa, icp]), "header_id": dh, "created_at": t, "updated_at": t})
