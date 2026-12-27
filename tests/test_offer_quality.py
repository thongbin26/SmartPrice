from smartprice.offer_quality import battery_mah, operating_system, ois_flag, network_flag

def test_battery_requires_capacity():
    assert battery_mah("45 W, 5000 mAh") == 5000
    assert battery_mah("10.000 mAh") == 10000
    assert battery_mah("45 W") == ""
    assert battery_mah("5000", capacity_field=True) == 5000
    assert battery_mah("10001 W") == ""

def test_os_does_not_confuse_android_skin_with_ios():
    assert operating_system("Android 14, Flyme AIOS", "Meizu") == "Android"
    assert operating_system("HiOS 14", "Tecno") == "Android"
    assert operating_system("iOS", "Tecno") == ""
    assert operating_system("iOS 18", "Apple") == "iOS"

def test_ois_unknown_when_not_reported():
    assert ois_flag("Camera 50 MP") == ""
    assert ois_flag("Không hỗ trợ OIS") == 0
    assert ois_flag("50 MP, OIS") == 1

def test_network_title_takes_priority():
    assert network_flag("Galaxy A 4G", "5G") == 0
    assert network_flag("Galaxy A 5G") == 1
    assert network_flag("Galaxy A", "4G") == ""
    assert network_flag("Galaxy A", "Không hỗ trợ 5G") == 0
