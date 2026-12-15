"""Tests for QnapClient."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from aioresponses import aioresponses

from qnap_client import QnapClient, QnapAuthError
from qnap_client.models import DriveHealth, FanStatus, FirmwareUpdate, PowerSupply, StoragePool, SystemHealth, NetworkInterface, VolumeStats


FIXTURES = Path(__file__).parent / "fixtures"

BASE = "http://192.168.1.100:8080"
LOGIN_URL = f"{BASE}/cgi-bin/authLogin.cgi"

# Regex patterns — match base URL + any query params (sid gets appended)
RE_SYSINFO = re.compile(r"http://192\.168\.1\.100:8080/cgi-bin/management/manaRequest\.cgi.*")
RE_FIRM = re.compile(r"http://192\.168\.1\.100:8080/cgi-bin/sys/sysRequest\.cgi.*")
RE_NET = re.compile(r"http://192\.168\.1\.100:8080/cgi-bin/management/chartReq\.cgi.*")
RE_NET_USAGE = re.compile(
    r"http://192\.168\.1\.100:8080/cgi-bin/management/chartReq\.cgi.*chart_func=net_usage.*"
)
RE_BANDWIDTH = re.compile(
    r"http://192\.168\.1\.100:8080/cgi-bin/management/chartReq\.cgi.*chart_func=bandwidth.*"
)
RE_DISK_USAGE = re.compile(
    r"http://192\.168\.1\.100:8080/cgi-bin/management/chartReq\.cgi.*chart_func=disk_usage.*"
)
RE_VOL_INDEX = re.compile(
    r"http://192\.168\.1\.100:8080/cgi-bin/disk/disk_manage\.cgi.*extra_vol_index=1.*"
)
RE_QSMART = re.compile(r"http://192\.168\.1\.100:8080/cgi-bin/disk/qsmart\.cgi.*")
RE_POOL_INDEX = re.compile(
    r"http://192\.168\.1\.100:8080/cgi-bin/disk/disk_manage\.cgi.*extra_pool_index=1.*"
)
RE_POOL_INFO_1 = re.compile(
    r"http://192\.168\.1\.100:8080/cgi-bin/disk/disk_manage\.cgi.*[?&]poolID=1(&.*)?$"
)
RE_POOL_INFO_2 = re.compile(
    r"http://192\.168\.1\.100:8080/cgi-bin/disk/disk_manage\.cgi.*[?&]poolID=2(&.*)?$"
)

LOGIN_OK = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot><authPassed>1</authPassed><authSid>abc123sid</authSid></QDocRoot>"""

LOGIN_FAIL = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot><authPassed>0</authPassed><authSid></authSid></QDocRoot>"""

HEALTH_OK = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot><sysHealth><status>Ready</status></sysHealth></QDocRoot>"""

FIRMWARE_NO_NEW_VERSION = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot><firmware><curVersion>5.1.0.2466</curVersion></firmware></QDocRoot>"""

FIRMWARE_UPDATE_AVAILABLE = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot><firmware><curVersion>5.1.0.2466</curVersion><newVersion>5.2.0.2500</newVersion></firmware></QDocRoot>"""

# QTS 5.2.x shape (confirmed live on a TS-464eU): no top-level newVersion at
# all — it's nested under func/ownContent/official/newVersion, with a
# "recommended" block that reports the literal string "none" even though an
# official update exists.
FIRMWARE_UPDATE_QTS52_NESTED = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot>
  <firmware><version>5.2.9</version></firmware>
  <func>
    <ownContent>
      <official><newVersion>5.2.11.3683 Build 20261114</newVersion></official>
      <recommended><newVersion>none</newVersion></recommended>
    </ownContent>
  </func>
</QDocRoot>"""

NET_TWO_IFACES = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot>
  <net>
    <eth0><mac>00:11:22:33:44:55</mac><ip>192.168.1.100</ip><rx>1024</rx><tx>512</tx></eth0>
    <eth1><mac>00:11:22:33:44:56</mac><ip>192.168.1.101</ip><rx>2048</rx><tx>1024</tx></eth1>
  </net>
</QDocRoot>"""

# Sysinfo response with NIC metadata (nic_cnt=2, two NICs with link status/mask/speed)
SYSINFO_NIC_META = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot>
  <func>
    <ownContent>
      <root>
        <nic_cnt>2</nic_cnt>
        <eth_status1>1</eth_status1>
        <eth_max_speed1>1000</eth_max_speed1>
        <eth_mask1>255.255.255.0</eth_mask1>
        <eth_mac1>00:11:22:33:44:55</eth_mac1>
        <eth_ip1>192.168.1.100</eth_ip1>
        <rx_packet1>1000</rx_packet1>
        <tx_packet1>2000</tx_packet1>
        <err_packet1>0</err_packet1>
        <eth_status2>1</eth_status2>
        <eth_max_speed2>1000</eth_max_speed2>
        <eth_mask2>255.255.255.0</eth_mask2>
        <eth_mac2>00:11:22:33:44:56</eth_mac2>
        <eth_ip2>192.168.1.101</eth_ip2>
        <rx_packet2>500</rx_packet2>
        <tx_packet2>300</tx_packet2>
        <err_packet2>0</err_packet2>
      </root>
    </ownContent>
  </func>
</QDocRoot>"""


@pytest.fixture
async def client() -> QnapClient:  # type: ignore[override]
    c = QnapClient("192.168.1.100", 8080, "admin", "password")
    yield c
    if c._session and not c._session.closed:
        await c._session.close()


@pytest.mark.asyncio
async def test_login_success(client: QnapClient) -> None:
    """Successful login stores session ID."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        await client._ensure_session()
        await client.login()
    assert client._sid == "abc123sid"


@pytest.mark.asyncio
async def test_login_failure_raises(client: QnapClient) -> None:
    """Failed login raises QnapAuthError and leaves sid as None."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_FAIL)
        await client._ensure_session()
        with pytest.raises(QnapAuthError):
            await client.login()
    assert client._sid is None


@pytest.mark.asyncio
async def test_system_health(client: QnapClient) -> None:
    """get_system_health returns correct status string."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_SYSINFO, body=HEALTH_OK)
        await client._ensure_session()
        await client.login()
        health = await client.get_system_health()
    assert isinstance(health, SystemHealth)
    assert health.status == "Ready"


@pytest.mark.asyncio
async def test_firmware_update_missing_new_version(client: QnapClient) -> None:
    """get_firmware_update handles missing newVersion key — returns latest_version=None."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_FIRM, body=FIRMWARE_NO_NEW_VERSION)
        await client._ensure_session()
        await client.login()
        result = await client.get_firmware_update()
    assert isinstance(result, FirmwareUpdate)
    assert result.current_version == "5.1.0.2466"
    assert result.latest_version is None  # Must NOT crash


@pytest.mark.asyncio
async def test_firmware_update_available(client: QnapClient) -> None:
    """get_firmware_update returns latest_version when an update exists."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_FIRM, body=FIRMWARE_UPDATE_AVAILABLE)
        await client._ensure_session()
        await client.login()
        result = await client.get_firmware_update()
    assert isinstance(result, FirmwareUpdate)
    assert result.current_version == "5.1.0.2466"
    assert result.latest_version == "5.2.0.2500"


@pytest.mark.asyncio
async def test_firmware_update_qts52_nested_official_version(
    client: QnapClient,
) -> None:
    """get_firmware_update finds newVersion nested under official on QTS 5.2.x.

    Regression test: this shape previously left latest_version as None even
    though an official update was available, because the parser only looked
    for a top-level newVersion key.
    """
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_FIRM, body=FIRMWARE_UPDATE_QTS52_NESTED)
        await client._ensure_session()
        await client.login()
        result = await client.get_firmware_update()
    assert isinstance(result, FirmwareUpdate)
    assert result.current_version == "5.2.9"
    assert result.latest_version == "5.2.11.3683"


@pytest.mark.asyncio
async def test_network_interfaces_parsed(client: QnapClient) -> None:
    """get_network_interfaces parses both interfaces correctly, including NIC metadata."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_NET, body=NET_TWO_IFACES)
        m.get(RE_SYSINFO, body=SYSINFO_NIC_META)
        await client._ensure_session()
        await client.login()
        ifaces = await client.get_network_interfaces()
    assert len(ifaces) == 2
    names = [i.name for i in ifaces]
    assert "eth0" in names
    assert "eth1" in names
    eth0 = next(i for i in ifaces if i.name == "eth0")
    assert eth0.ip == "192.168.1.100"
    assert eth0.link_status == "Up"
    assert eth0.max_speed == 1000
    assert eth0.mask == "255.255.255.0"


# QTS 5.2.x shape (confirmed live on a TS-464eU): no hdList/hdInfo block at
# all — per-drive temperature and metadata are flat numbered keys directly
# on func/ownContent/root instead. No true SMART health status anywhere.
HD_SMART_QTS52_FLAT = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot>
  <func>
    <ownContent>
      <root>
        <disk_num>4</disk_num>
        <disk_installed1>1</disk_installed1>
        <tempc1>30</tempc1>
        <hd_pd_alias1>3.5" SATA SSD 1</hd_pd_alias1>
        <disk_installed2>1</disk_installed2>
        <tempc2>31</tempc2>
        <hd_pd_alias2>3.5" SATA SSD 2</hd_pd_alias2>
        <disk_installed3>0</disk_installed3>
        <disk_installed4>1</disk_installed4>
        <tempc4>32</tempc4>
        <hd_pd_alias4>3.5" SATA SSD 4</hd_pd_alias4>
      </root>
    </ownContent>
  </func>
</QDocRoot>"""


# What a TS-h1887XU-RP (QuTS hero) sends a delegated System Monitoring
# account for chart_func=net_usage: authPassed 0 and nothing else, as HTTP 200.
NET_USAGE_NO_NET_BLOCK = """<?xml version="1.0" encoding="UTF-8"?>
<QDocRoot version="1.0"><authPassed>0</authPassed></QDocRoot>"""


@pytest.mark.asyncio
async def test_network_interfaces_quts_hero_bandwidth_chart(client: QnapClient) -> None:
    """get_network_interfaces falls back to the bandwidth chart on QuTS hero.

    Regression test: a TS-h1887XU-RP reported 0 rx/tx on every interface,
    because chart_func=net_usage has no net block there. Both fixtures are
    real responses from that NAS (QuTS hero h5.2.10) with the hostname and
    addresses replaced. rx/tx in the bandwidth chart are bytes over a
    5-second interval.
    """
    bandwidth = (FIXTURES / "quts_hero_bandwidth.xml").read_text(encoding="utf-8")
    sysinfo = (FIXTURES / "quts_hero_sysinfo.xml").read_text(encoding="utf-8")
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_NET_USAGE, body=NET_USAGE_NO_NET_BLOCK)
        m.get(RE_BANDWIDTH, body=bandwidth)
        m.get(RE_SYSINFO, body=sysinfo)
        await client._ensure_session()
        await client.login()
        ifaces = await client.get_network_interfaces()
    assert [i.name for i in ifaces] == ["eth0", "eth1", "eth2", "eth3", "eth4", "eth5"]
    eth4 = next(i for i in ifaces if i.name == "eth4")
    assert eth4.rx_bytes_per_sec == pytest.approx(24072227 / 5)
    assert eth4.tx_bytes_per_sec == pytest.approx(3361669 / 5)
    assert eth4.link_status == "Up"
    assert eth4.max_speed == 25000
    assert eth4.ip == "192.0.2.10"
    eth0 = next(i for i in ifaces if i.name == "eth0")
    assert eth0.rx_bytes_per_sec == 0.0
    assert eth0.link_status == "Down"


@pytest.mark.asyncio
async def test_network_interfaces_no_bandwidth_chart(client: QnapClient) -> None:
    """A NAS with neither chart still returns the sysinfo NIC metadata."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_NET_USAGE, body=NET_USAGE_NO_NET_BLOCK)
        m.get(RE_BANDWIDTH, status=404)
        m.get(RE_SYSINFO, body=SYSINFO_NIC_META)
        await client._ensure_session()
        await client.login()
        ifaces = await client.get_network_interfaces()
    assert [i.name for i in ifaces] == ["eth0", "eth1"]
    assert all(i.rx_bytes_per_sec == 0.0 for i in ifaces)
    assert ifaces[0].link_status == "Up"


def _flat_drive_keys(aliases: dict[int, str], disk_num: int) -> str:
    """A sysinfo response holding only the flat per-drive keys."""
    keys = "".join(
        f"<disk_installed{n}>{1 if n in aliases else 0}</disk_installed{n}>"
        + (
            f"<tempc{n}>30</tempc{n}><hd_pd_alias{n}>{aliases[n]}</hd_pd_alias{n}>"
            if n in aliases
            else ""
        )
        for n in range(1, disk_num + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><QDocRoot><func><ownContent><root>'
        f"<disk_num>{disk_num}</disk_num>{keys}</root></ownContent></func></QDocRoot>"
    )


def _smart_entry(hd_no: str, alias: str, model: str = "", temp: str = "") -> str:
    """One Disk_Info/entry of the SMART page. No model: an empty slot."""
    status = "0" if model else "-5"
    return (
        f"<entry><Disk_Alias>{alias}</Disk_Alias><Disk_Status>{status}</Disk_Status>"
        f"<HDNo>{hd_no}</HDNo><Vendor>{model}</Vendor><Health>OK</Health>"
        f"<Temperature><oC>{temp}</oC><oF></oF></Temperature>"
        f"<Model>{model}</Model></entry>"
    )


def _smart_page(*entries: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><QDocRoot><Disk_Info>'
        + "".join(entries)
        + "</Disk_Info></QDocRoot>"
    )


async def _drive_health(
    client: QnapClient, sysinfo: str, qsmart: str | None = None, status: int = 200
) -> list[DriveHealth]:
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_SYSINFO, body=sysinfo)
        if qsmart is None:
            m.get(RE_QSMART, status=status)
        else:
            m.get(RE_QSMART, body=qsmart)
        await client._ensure_session()
        await client.login()
        return await client.get_drive_health()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [404, 403])
async def test_drive_health_qts52_flat_sysinfo_keys(
    client: QnapClient, status: int
) -> None:
    """get_drive_health falls back to flat sysinfo keys on QTS 5.2.x.

    Regression test: this shape previously returned an empty list (no drive
    entities created at all) because the parser only looked for a
    hdList/hdInfo block that doesn't exist on this firmware. Also confirms
    a non-installed slot (disk_installed3=0) is skipped and health stays
    empty rather than being guessed. The SMART page isn't served here (or
    not to this account), so the flat keys are the whole answer.
    """
    drives = await _drive_health(client, HD_SMART_QTS52_FLAT, status=status)
    assert len(drives) == 3
    numbers = [d.drive_number for d in drives]
    assert numbers == [1, 2, 4]
    drive1 = next(d for d in drives if d.drive_number == 1)
    assert isinstance(drive1, DriveHealth)
    assert drive1.temperature == 30
    assert drive1.model == '3.5" SATA SSD 1'
    assert drive1.health == ""


@pytest.mark.asyncio
async def test_drive_health_quts_hero_smart_page(client: QnapClient) -> None:
    """get_drive_health reads every drive, with health, from the SMART page.

    Regression test: a TS-h1887XU-RP with 18 drives returned 12, all with an
    empty health, because the flat sysinfo keys cover only its 3.5" bays.
    The SMART page is a real response from that NAS (QuTS hero h5.2.10) with
    the hostname and serial numbers replaced. The flat keys are the ones it
    sends for hd_smart=1: twelve bays, '3.5" SATA HDD 1' to '12'.

    The 3.5" bays keep the numbers the flat keys give them (1-12), though
    the SMART page has them as slots 7-18. The six 2.5" bays follow, 13-18.
    """
    sysinfo = _flat_drive_keys(
        {n: f'3.5" SATA HDD {n}' for n in range(1, 13)}, disk_num=12
    )
    qsmart = (FIXTURES / "quts_hero_qsmart.xml").read_text(encoding="utf-8")
    drives = await _drive_health(client, sysinfo, qsmart)
    assert [d.drive_number for d in drives] == list(range(1, 19))
    assert all(d.health == "OK" for d in drives)
    assert drives[0] == DriveHealth(
        drive_number=1, model="ST16000NM000J-2TW103", health="OK", temperature=32
    )
    assert [d.model for d in drives[:12]] == ["ST16000NM000J-2TW103"] * 12
    assert drives[12] == DriveHealth(
        drive_number=13, model="SSD 870 EVO 1TB", health="OK", temperature=48
    )
    assert [d.model for d in drives[12:]] == ["SSD 870 EVO 1TB"] * 6


@pytest.mark.asyncio
async def test_drive_health_smart_page_empty_slots(client: QnapClient) -> None:
    """Empty slots on the SMART page aren't drives and don't move the numbers.

    Hand-written from a TS-464eU (QTS 5.2.x) with two empty M.2 slots: the
    SMART page lists them ahead of the four SATA bays with Disk_Status -5,
    no Model, no temperature and Health "OK". The four drives stay 1-4, as
    the flat keys number them, and now have a health and a model.
    """
    sysinfo = _flat_drive_keys(
        {n: f'3.5" SATA SSD {n}' for n in range(1, 5)}, disk_num=4
    )
    qsmart = _smart_page(
        _smart_entry("0:1", "M.2 PCIe SSD 1"),
        _smart_entry("0:2", "M.2 PCIe SSD 2"),
        *(
            _smart_entry(f"0:{n + 2}", f'3.5" SATA SSD {n}', "CT1000", str(30 + n))
            for n in range(1, 5)
        ),
    )
    drives = await _drive_health(client, sysinfo, qsmart)
    assert drives == [
        DriveHealth(drive_number=n, model="CT1000", health="OK", temperature=30 + n)
        for n in range(1, 5)
    ]


@pytest.mark.asyncio
async def test_drive_health_smart_page_extra_drives(client: QnapClient) -> None:
    """Drives the flat keys leave out are numbered after the flat ones.

    Hand-written: bays 1, 2 and 4 of four hold drives (HD_SMART_QTS52_FLAT),
    M.2 slot 2 holds one and slot 1 is empty, and an expansion unit has a
    drive whose bay name is also one of the NAS's. The M.2 drive is
    disk_num + its slot, whether or not slot 1 is filled. The expansion
    unit's drive takes the next free number after disk_num.
    """
    qsmart = _smart_page(
        _smart_entry("0:1", "M.2 PCIe SSD 1"),
        _smart_entry("0:2", "M.2 PCIe SSD 2", "NVME", "40"),
        _smart_entry("0:3", '3.5" SATA SSD 1', "A", "31"),
        _smart_entry("0:4", '3.5" SATA SSD 2', "B", "--"),
        _smart_entry("0:5", '3.5" SATA SSD 3'),
        _smart_entry("0:6", '3.5" SATA SSD 4', "D", "33"),
        _smart_entry("1:1", '3.5" SATA SSD 1', "E", "35"),
    )
    drives = await _drive_health(client, HD_SMART_QTS52_FLAT, qsmart)
    assert drives == [
        DriveHealth(drive_number=1, model="A", health="OK", temperature=31),
        DriveHealth(drive_number=2, model="B", health="OK", temperature=31),
        DriveHealth(drive_number=4, model="D", health="OK", temperature=33),
        DriveHealth(drive_number=5, model="E", health="OK", temperature=35),
        DriveHealth(drive_number=6, model="NVME", health="OK", temperature=40),
    ]


@pytest.mark.asyncio
async def test_drive_health_smart_page_other_bay_names(client: QnapClient) -> None:
    """If the bay names don't line up, the flat keys' answer stands.

    Hand-written: the SMART page names its bays differently from the flat
    keys. Without a match there is no telling which of its entries are the
    drives the flat keys already list, so none is added.
    """
    qsmart = _smart_page(
        _smart_entry("0:1", "Disk 1", "A", "31"),
        _smart_entry("0:2", "Disk 2", "B", "32"),
        _smart_entry("0:4", "Disk 4", "D", "33"),
    )
    drives = await _drive_health(client, HD_SMART_QTS52_FLAT, qsmart)
    assert [(d.drive_number, d.model, d.health) for d in drives] == [
        (1, '3.5" SATA SSD 1', ""),
        (2, '3.5" SATA SSD 2', ""),
        (4, '3.5" SATA SSD 4', ""),
    ]


@pytest.mark.asyncio
async def test_fans_quts_hero_flat_sysinfo_keys(client: QnapClient) -> None:
    """get_fans reads the flat sysfan keys QuTS hero sends.

    Regression test: a TS-h1887XU-RP returned an empty list because the
    parser only looked for a sysfan block, which this response doesn't have.
    The fixture is a real sysinfo response from that NAS (QuTS hero
    h5.2.10), with the hostname, serial number and addresses replaced.
    """
    body = (FIXTURES / "quts_hero_sysinfo.xml").read_text(encoding="utf-8")
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_SYSINFO, body=body)
        await client._ensure_session()
        await client.login()
        fans = await client.get_fans()
    assert fans == [
        FanStatus(fan_number=1, speed_rpm=7756),
        FanStatus(fan_number=2, speed_rpm=7673),
        FanStatus(fan_number=3, speed_rpm=7539),
        FanStatus(fan_number=4, speed_rpm=7592),
    ]


@pytest.mark.asyncio
async def test_power_supplies_quts_hero(client: QnapClient) -> None:
    """get_power_supplies reads both supplies of a redundant-PSU model.

    Same real sysinfo response as the fan test (TS-h1887XU-RP, QuTS hero
    h5.2.10), which has two healthy power supplies.
    """
    body = (FIXTURES / "quts_hero_sysinfo.xml").read_text(encoding="utf-8")
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_SYSINFO, body=body)
        await client._ensure_session()
        await client.login()
        psus = await client.get_power_supplies()
    assert psus == [
        PowerSupply(psu_number=1, status="ok", temperature=40, fan_speed_rpm=2700),
        PowerSupply(psu_number=2, status="ok", temperature=40, fan_speed_rpm=4440),
    ]


@pytest.mark.asyncio
async def test_power_supplies_failed_removed_and_absent(client: QnapClient) -> None:
    """A failed, a removed and an absent supply are told apart.

    The real response edited by hand, since the NAS it came from had two
    healthy supplies: supply 1 failed with its sensors still reading,
    supply 2 pulled out (status, temperature and fan all -1), and a third
    slot the model doesn't have (status -2), which is left out.
    """
    body = (FIXTURES / "quts_hero_sysinfo.xml").read_text(encoding="utf-8")
    for old, new in (
        ("<Power1Status>0</Power1Status>", "<Power1Status>-1</Power1Status>"),
        ("<Power2Temp>40</Power2Temp>", "<Power2Temp>-1</Power2Temp>"),
        (
            "<Power2Status>0</Power2Status>",
            "<Power2Status>-1</Power2Status><Power3Status>-2</Power3Status>",
        ),
        (
            "<PowerFanStatus2>4440</PowerFanStatus2>",
            "<PowerFanStatus2>-1</PowerFanStatus2>",
        ),
    ):
        assert old in body
        body = body.replace(old, new)
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_SYSINFO, body=body)
        await client._ensure_session()
        await client.login()
        psus = await client.get_power_supplies()
    assert psus == [
        PowerSupply(psu_number=1, status="failed", temperature=40, fan_speed_rpm=2700),
        PowerSupply(
            psu_number=2, status="removed", temperature=None, fan_speed_rpm=None
        ),
    ]


@pytest.mark.asyncio
async def test_power_supplies_not_reported(client: QnapClient) -> None:
    """A model that sends no Power keys gives an empty list."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_SYSINFO, body=HD_SMART_QTS52_FLAT)
        await client._ensure_session()
        await client.login()
        psus = await client.get_power_supplies()
    assert psus == []


@pytest.mark.asyncio
async def test_storage_pools_quts_hero(client: QnapClient) -> None:
    """get_storage_pools reads both ZFS pools of a QuTS hero NAS.

    The fixtures are real responses from a TS-h1887XU-RP (QuTS hero
    h5.2.10) with the hostname replaced and the list of installed apps
    removed: the pool index, then one Pool_Info response per pool. Pool 1 is
    an SSD mirror, pool 2 the hard drive pool.
    """
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(
            RE_POOL_INDEX,
            body=(FIXTURES / "quts_hero_pool_index.xml").read_text(encoding="utf-8"),
        )
        m.get(
            RE_POOL_INFO_1,
            body=(FIXTURES / "quts_hero_pool_info_1.xml").read_text(encoding="utf-8"),
        )
        m.get(
            RE_POOL_INFO_2,
            body=(FIXTURES / "quts_hero_pool_info_2.xml").read_text(encoding="utf-8"),
        )
        await client._ensure_session()
        await client.login()
        pools = await client.get_storage_pools()
    assert pools == [
        StoragePool(
            pool_id=1,
            status=0,
            total_bytes=2800318676992,
            used_bytes=555628394577,
            free_bytes=1964658414716,
            alert_threshold_percent=80,
            over_threshold=False,
            is_ssd=True,
        ),
        StoragePool(
            pool_id=2,
            status=0,
            total_bytes=152832116260864,
            used_bytes=97793119860275,
            free_bytes=47397390587546,
            alert_threshold_percent=80,
            over_threshold=False,
            is_ssd=False,
        ),
    ]


@pytest.mark.asyncio
async def test_storage_pools_not_reported(client: QnapClient) -> None:
    """A NAS with no pool index gives an empty list, however it says so."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(RE_POOL_INDEX, body=HEALTH_OK)
        m.get(RE_POOL_INDEX, status=404)
        m.get(RE_POOL_INDEX, body="Not found")
        await client._ensure_session()
        await client.login()
        assert await client.get_storage_pools() == []
        assert await client.get_storage_pools() == []
        assert await client.get_storage_pools() == []


@pytest.mark.asyncio
async def test_storage_pools_skips_pool_without_figures(client: QnapClient) -> None:
    """A pool the index lists but Pool_Info has no row for is left out."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(
            RE_POOL_INDEX,
            body=(FIXTURES / "quts_hero_pool_index.xml").read_text(encoding="utf-8"),
        )
        m.get(RE_POOL_INFO_1, body=HEALTH_OK)
        m.get(
            RE_POOL_INFO_2,
            body=(FIXTURES / "quts_hero_pool_info_2.xml").read_text(encoding="utf-8"),
        )
        await client._ensure_session()
        await client.login()
        pools = await client.get_storage_pools()
    assert [pool.pool_id for pool in pools] == [2]


def _mock_quts_hero_storage(m: aioresponses, volume_index: str | None = None) -> None:
    """Serve the real QuTS hero disk usage, volume index and pool responses."""
    for pattern, name in (
        (RE_DISK_USAGE, "quts_hero_disk_usage.xml"),
        (RE_VOL_INDEX, "quts_hero_volume_index.xml"),
        (RE_POOL_INDEX, "quts_hero_pool_index.xml"),
        (RE_POOL_INFO_1, "quts_hero_pool_info_1.xml"),
        (RE_POOL_INFO_2, "quts_hero_pool_info_2.xml"),
    ):
        body = (FIXTURES / name).read_text(encoding="utf-8")
        if pattern is RE_VOL_INDEX and volume_index is not None:
            body = volume_index
        m.get(pattern, body=body)


@pytest.mark.asyncio
async def test_volumes_quts_hero_thin_free_capped_at_pool(client: QnapClient) -> None:
    """get_volumes caps a thin volume's free space at what its pool has left.

    Regression test: on a TS-h1887XU-RP every shared folder is a thin volume
    and reported the whole pool, less its own data, as free. The fixtures
    are real responses from that NAS (QuTS hero h5.2.10) with the hostname
    and share names replaced. Pool 2 is 152.8 TB with 47.4 TB free.
    """
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        _mock_quts_hero_storage(m)
        await client._ensure_session()
        await client.login()
        volumes = {v.name: v for v in await client.get_volumes()}
    assert len(volumes) == 12

    # On pool 2, no quota: reported 77.7 TB free, the pool has 47.4 TB.
    library = volumes["Library"]
    assert library.used_bytes == 75138236665856
    assert library.free_bytes == 47397390587546
    assert library.total_bytes == library.used_bytes + library.free_bytes

    # On pool 2 with a 1 TiB quota, which is less than the pool has left.
    assert volumes["homes"] == VolumeStats(
        name="homes",
        total_bytes=1099511627776,
        used_bytes=28626944,
        free_bytes=1099483000832,
        status="0",
    )

    # On pool 1, the SSD pool, which has 1.96 TB free.
    assert volumes["Container"].free_bytes == 1964658414716


@pytest.mark.asyncio
async def test_volumes_thick_volume_not_capped(client: QnapClient) -> None:
    """A thick volume keeps its own free space, whatever its pool has left.

    The real volume index edited by hand, since every data volume on the NAS
    it came from is thin: Library (volume 11) is marked thick.
    """
    index = (FIXTURES / "quts_hero_volume_index.xml").read_text(encoding="utf-8")
    start = index.index("<vol_no>11</vol_no>")
    end = index.index("</row>", start)
    row = index[start:end]
    assert "<thin_volume>yes</thin_volume>" in row
    index = (
        index[:start]
        + row.replace("<thin_volume>yes</thin_volume>", "<thin_volume>no</thin_volume>")
        + index[end:]
    )
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        _mock_quts_hero_storage(m, volume_index=index)
        await client._ensure_session()
        await client.login()
        volumes = {v.name: v for v in await client.get_volumes()}
    assert volumes["Library"].total_bytes == 152832116260864
    assert volumes["Library"].free_bytes == 77693879595008
    assert volumes["Archive"].free_bytes == 47397390587546


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [404, 403])
async def test_volumes_without_volume_index(client: QnapClient, status: int) -> None:
    """A NAS that doesn't serve the volume index, or refuses it to this
    account, reports volumes as before."""
    with aioresponses() as m:
        m.post(LOGIN_URL, body=LOGIN_OK)
        m.get(
            RE_DISK_USAGE,
            body=(FIXTURES / "quts_hero_disk_usage.xml").read_text(encoding="utf-8"),
        )
        m.get(RE_VOL_INDEX, status=status)
        await client._ensure_session()
        await client.login()
        volumes = {v.name: v for v in await client.get_volumes()}
    assert volumes["Library"].total_bytes == 152832116260864
    assert volumes["Library"].free_bytes == 77693879595008
