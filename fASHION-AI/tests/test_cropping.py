"""
Tests for _crop_to_labels / _has_person / color_palette on RGBA crops.
They feed synthetic (labels, confidence) maps straight into the cropping
logic, so no segmentation inference runs - these lock in the mask cleanup
rules, not the model's accuracy.
"""
import numpy as np
from PIL import Image

import main

ID = main._seg_label2id
SKIN_TONE = (205, 150, 120)  # inside _skin_mask's YCbCr range - also a real khaki/tan


def seg(shape=(400, 400)):
    return np.full(shape, ID["background"]), np.ones(shape, dtype=np.float32)


def photo(shape=(400, 400), color=(40, 40, 40)):
    return Image.new("RGB", shape[::-1], color)


def alpha(crop):
    return np.array(crop)[..., 3] > 0


def test_keeps_both_shoes():
    labels, conf = seg()
    labels[300:360, 40:140] = ID["left-shoe"]
    labels[300:360, 260:360] = ID["right-shoe"]
    crop = main._crop_to_labels(photo(), (labels, conf), main.GARMENT_LABEL_GROUPS["shoes"])
    # the crop must span both shoes, not just one
    assert crop.width > 300


def test_drops_small_stray_blob():
    labels, conf = seg()
    labels[100:300, 100:300] = ID["pants"]
    labels[5:12, 380:390] = ID["pants"]  # stray shadow, far off
    crop = main._crop_to_labels(photo(), (labels, conf), ["pants"])
    assert crop.width < 230 and crop.height < 230


def test_confident_tan_garment_keeps_its_pixels():
    img = photo(color=SKIN_TONE)
    labels, conf = seg()
    labels[100:300, 100:300] = ID["upper-clothes"]
    conf[100:300, 100:300] = 0.95
    crop = main._crop_to_labels(img, (labels, conf), ["upper-clothes"])
    assert alpha(crop).mean() > 0.85  # no holes punched by the skin filter


def test_low_confidence_skin_is_removed():
    img = np.full((400, 400, 3), 30, dtype=np.uint8)
    img[100:300, 250:300] = SKIN_TONE  # a hand resting on a dark shirt
    labels, conf = seg()
    labels[100:300, 100:300] = ID["upper-clothes"]
    conf[100:300, 250:300] = 0.7  # model unsure about the hand
    crop = main._crop_to_labels(Image.fromarray(img), (labels, conf), ["upper-clothes"])
    rgba = np.array(crop)
    hand = np.all(rgba[..., :3] == SKIN_TONE, axis=-1)
    assert not (hand & (rgba[..., 3] > 0)).any()


def test_low_confidence_pixels_dropped_and_missing_garment_is_none():
    labels, conf = seg()
    labels[100:300, 100:300] = ID["pants"]
    conf[:] = 0.3
    assert main._crop_to_labels(photo(), (labels, conf), ["pants"]) is None


def test_crop_rgb_is_white_filled_for_clip():
    labels, conf = seg()
    labels[100:300, 100:200] = ID["pants"]
    labels[100:300, 200:300] = ID["upper-clothes"]
    crop = main._crop_to_labels(photo(), (labels, conf), ["pants"])
    rgb = np.array(crop.convert("RGB"))
    assert np.all(rgb[~alpha(crop)] == 255)


def test_white_garment_palette_reads_alpha():
    img = photo(color=(255, 255, 255))
    labels, conf = seg()
    labels[100:300, 100:300] = ID["upper-clothes"]
    crop = main._crop_to_labels(img, (labels, conf), ["upper-clothes"])
    pal = main.color_palette(crop)
    assert len(pal) == 1 and min(pal[0]["color"]) > 250


def test_has_person():
    labels, _ = seg()
    assert not main._has_person(labels)
    labels[20:60, 180:220] = ID["face"]
    assert main._has_person(labels)


def test_product_shot_cutout_rejects_featureless_photos():
    if main._REMBG is None:
        return  # rembg not installed: product shots stay uncropped, nothing to test
    for color in [(255, 255, 255), (10, 10, 10), (200, 30, 30)]:
        assert main._cutout_product_shot(Image.new("RGB", (64, 64), color)) is None


def test_product_shot_cutout_isolates_flat_lay():
    if main._REMBG is None:
        return
    from PIL import ImageDraw
    img = Image.new("RGB", (512, 512), (225, 215, 200))
    ImageDraw.Draw(img).polygon([(150, 120), (362, 120), (430, 200), (380, 230), (360, 200), (360, 420),
                                 (152, 420), (152, 200), (132, 230), (82, 200)], fill=(30, 60, 140))
    crop = main._cutout_product_shot(img)
    assert crop is not None and crop.mode == "RGBA"
    assert 300 < crop.width < 400 and 270 < crop.height < 340
