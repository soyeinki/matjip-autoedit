from matjip.media import _device, _fps


def test_fps_parses_fraction():
    assert _fps("30000/1001") == 29.97
    assert _fps("60/1") == 60.0


def test_device_detection():
    assert _device({"com.apple.quicktime.model": "iPhone 17 Pro"}) == "아이폰"
    assert _device({"encoder": "DJI OsmoPocket4"}) == "오즈모"
    assert _device({}) == "알 수 없음"
