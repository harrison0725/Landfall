from landfall.occupancy import display_address, label


def test_apartments_are_not_second_homes():
    # a 322-unit apartment tower owned by a company has no homestead, but people live there
    assert label({"homestead": False, "land_use": "003", "res_units": 322}) == "apartments"
    assert label({"homestead": False, "land_use": "003", "res_units": 322, "upkeep": {"looks_vacant": "yes"}}) == "apartments"
    assert label({"homestead": False, "land_use": "012", "res_units": 40}) == "apartments"
    assert label({"occtype": "RES3C"}) == "apartments"  # outside Florida: structure inventory


def test_houses_keep_their_labels():
    assert label({"homestead": True, "land_use": "008", "res_units": 2}) == "owner"  # owner-lived duplex
    assert label({"homestead": False, "land_use": "001"}) == "other"
    assert label({"homestead": False, "land_use": "001", "vacation_rental": True}) == "rental"
    assert label({"homestead": False, "land_use": "017"}) is None  # office
    assert label({"occtype": "RES1"}) is None


def test_display_address():
    assert display_address("211 SECOND ST", "CEDAR KEY") == "211 Second St, Cedar Key"
    assert display_address("11 OLD MILL DR U10-F", "CEDAR KEY", building=True) == "11 Old Mill Dr, Cedar Key"
    assert display_address("16350 SW 120TH PL", "CEDAR KEY") == "16350 SW 120th Pl, Cedar Key"
