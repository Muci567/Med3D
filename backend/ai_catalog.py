"""Stable project labels; registration is not independent clinical validation."""

# Never renumber the original seven labels: published masks use these IDs.
_TARGETS = [
    ("liver", "肝脏", "organ", [200, 60, 60, 255]),
    ("kidney_left", "左肾", "organ", [240, 170, 50, 255]),
    ("kidney_right", "右肾", "organ", [80, 180, 240, 255]),
    ("hip_left", "左髋骨", "bone", [210, 210, 230, 255]),
    ("hip_right", "右髋骨", "bone", [170, 210, 210, 255]),
    ("femur_left", "左股骨", "bone", [220, 160, 220, 255]),
    ("femur_right", "右股骨", "bone", [160, 220, 160, 255]),
    ("lung_upper_lobe_left", "左肺上叶", "lung", [90, 190, 245, 255]),
    ("lung_lower_lobe_left", "左肺下叶", "lung", [70, 135, 215, 255]),
    ("lung_upper_lobe_right", "右肺上叶", "lung", [115, 220, 220, 255]),
    ("lung_middle_lobe_right", "右肺中叶", "lung", [85, 180, 155, 255]),
    ("lung_lower_lobe_right", "右肺下叶", "lung", [65, 145, 120, 255]),
    ("spleen", "脾脏", "organ", [175, 80, 170, 255]),
    ("gallbladder", "胆囊", "organ", [70, 180, 95, 255]),
    ("stomach", "胃", "organ", [230, 150, 140, 255]),
    ("pancreas", "胰腺", "organ", [235, 185, 105, 255]),
    ("urinary_bladder", "膀胱", "organ", [220, 195, 65, 255]),
    ("prostate", "前列腺", "organ", [160, 110, 210, 255]),
    ("trachea", "气管", "airway", [90, 220, 230, 255]),
    ("aorta", "主动脉", "vessel", [240, 70, 70, 255]),
    ("inferior_vena_cava", "下腔静脉", "vessel", [85, 110, 230, 255]),
    ("portal_vein_and_splenic_vein", "门静脉及脾静脉", "vessel", [155, 100, 225, 255]),
    ("iliac_artery_left", "左髂动脉", "vessel", [235, 100, 90, 255]),
    ("iliac_artery_right", "右髂动脉", "vessel", [210, 80, 100, 255]),
    ("iliopsoas_left", "左髂腰肌", "muscle", [200, 120, 90, 255]),
    ("iliopsoas_right", "右髂腰肌", "muscle", [190, 100, 100, 255]),
    ("gluteus_maximus_left", "左臀大肌", "muscle", [185, 100, 150, 255]),
    ("gluteus_maximus_right", "右臀大肌", "muscle", [170, 85, 135, 255]),
    ("gluteus_medius_left", "左臀中肌", "muscle", [210, 135, 180, 255]),
    ("gluteus_medius_right", "右臀中肌", "muscle", [195, 120, 165, 255]),
    ("gluteus_minimus_left", "左臀小肌", "muscle", [230, 155, 190, 255]),
    ("gluteus_minimus_right", "右臀小肌", "muscle", [210, 145, 175, 255]),
    ("autochthon_left", "左背部自有肌群", "muscle", [180, 130, 110, 255]),
    ("autochthon_right", "右背部自有肌群", "muscle", [165, 115, 100, 255]),
]
_TARGETS += [(f"rib_{side}_{number}", f"{chinese}第{number}肋骨", "bone",
              [210, 205, 175, 255] if side == "left" else [175, 205, 210, 255])
             for side, chinese in (("left", "左"), ("right", "右")) for number in range(1, 13)]

AI_TARGETS = {
    name: {"label_id": index, "display_name": chinese, "category": category, "color": color}
    for index, (name, chinese, category, color) in enumerate(_TARGETS, 1)
}

UNAVAILABLE_TARGETS = {
    "cartilage": "No general cartilage model; specialty-segment offers thyroid/cricoid cartilage only, not knee cartilage.",
    "peripheral_nerve": "Spinal cord segmentation is not peripheral nerve segmentation.",
    "tumour": "No universal tumour model; specialty-segment offers a separate liver_tumor model, not whole-liver coverage.",
    "bile_duct": "No registered bile-duct model; gallbladder is a different structure.",
    "ureter": "No registered ureter model; kidney/bladder labels do not supply ureters.",
    "bronchial_tree": "Trachea label does not supply a complete distal bronchial tree.",
}


def target_catalog():
    return {"schema_version": "1.0", "task": "total", "package_version": "2.18.0",
            "modality": "CT/HU", "targets": [{"name": name, **item} for name, item in AI_TARGETS.items()],
            "registration_is_accuracy_validation": False, "unavailable": UNAVAILABLE_TARGETS}
