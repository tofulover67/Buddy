"""Rebuild the five synthetic Color templates with Python 3.14+.

The application ships the finished DRX files. This tool runs offline and never
uses a project, image, Gallery still or any other user data. The clip version
contains empty correctors in a single chain. The track version is empty.
"""
from compression import zstd
from pathlib import Path
from struct import pack
from uuid import NAMESPACE_OID, uuid5

OUT = Path(__file__).resolve().parents[1] / "app/pages/buddy_edit/templates"
PRIMARY = ("Exposure", "Balance", "Contrast", "Saturation")
STAMP = 1735689600


def _uint(n):
    out = bytearray()
    while n >= 128:
        out.append(128 | (n & 127))
        n >>= 7
    out.append(n)
    return bytes(out)


def _fields(*pairs):
    """The grade body needs just three protobuf wire types."""
    data = bytearray()
    for tag, value in pairs:
        if isinstance(value, int):
            data += _uint(tag << 3) + _uint(value)
        elif isinstance(value, float):
            data += _uint((tag << 3) | 5) + pack("<f", value)
        else:
            data += _uint((tag << 3) | 2) + _uint(len(value)) + value
    return bytes(data)


def _terminal(node, offset, port):
    anchor = node + offset
    route = _fields((1, anchor + 16), (2, 64), (3, anchor), (4, node))
    return _fields((1, anchor), (2, port), (3, route))


def body(count):
    # Clip node IDs start at two. Resolve's numeric API indexes start at one.
    size = _fields((1, 1920), (2, 1080), (3, 1.), (4, 1920), (5, 1080),
                   (6, 1.), (7, 1920), (8, 1080), (9, 0xffffffff))
    header = _fields((1, count+1 if count else 0xffffffff), (2, 1), (3, size))
    tool = _fields((1, _fields((1, 0xc0000001), (2, _fields((2, 2))))))
    chain = []
    for index in range(1, count+1):
        title = [(6, PRIMARY[index-1].encode())] if index <= len(PRIMARY) else []
        node = _fields((1, index+1), (2, index), (4, 290 + 495*(index-1)), (5, 428),
                       *title, (7, 1), (8, 44), (9, b""), (10, tool), (12, STAMP))
        chain.append((7, node))
    for source in range(2, count+1):
        link = _fields((1, source), (3, source+1), (5, 64), (6, 64), (7, source+1))
        chain.append((8, link))
    if count:
        chain += [(9, _terminal(2, 6, 80)), (10, _terminal(count+1, 7, 64))]
    else:
        chain += [(4, 310722), (9, _fields((1, 2), (2, 64))), (10, _fields((1, 3), (2, 64)))]
    graph = header + _fields(*chain, (11, 1), (12, STAMP))
    output = _fields((4, 190), (5, 180), (7, 1), (8, 84 if count else 85),
                     (9, b""), (10, tool), (12, STAMP))
    return "81" + zstd.compress(_fields((1, graph), (3, output))).hex()


def template(count):
    def uid(part):
        return uuid5(NAMESPACE_OID, f"Buddy.Serial.{count}.{part}")

    def version(track):
        tag = "pTrackVer" if track else "pClipFullVer"
        return (f'<{tag}><ListMgt::LmVersion DbId="{uid(tag)}"><FieldsBlob/><Name/>'
                f'<HasCorrection>{str(not track).lower()}</HasCorrection><VerType>{int(track)}</VerType>'
                '<ImplVersion>1</ImplVersion><IncludedInRecording>true</IncludedInRecording>'
                '<FlatPassEnabled>false</FlatPassEnabled><RGBAOutputEnabled>false</RGBAOutputEnabled>'
                f'<Body>{body(0 if track else count)}</Body>'
                f'<UseVersionClipProcParams>true</UseVersionClipProcParams></ListMgt::LmVersion></{tag}>')

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!--DbAppVer="19.1.3.0007" DbPrjVer="14"-->
<Gallery::GyStill DbId="{uid('still')}">
 <FieldsBlob/><SrcHint/><SrcType>1</SrcType><GalleryPath/>
 <Label>Buddy Serial {count}</Label><RecTC>00:00:00:00</RecTC><SrcTC>00:00:00:00</SrcTC>
 <DpxDescriptor>50</DpxDescriptor><Width>1920</Width><Height>1080</Height>
 <BitDepth>10</BitDepth><PAR>1</PAR><Endianship>1</Endianship>
 <CreateTime>2025-01-01T00:00:00.000</CreateTime>
 {version(False)}
 {version(True)}
 <PrimaryCCMode>0</PrimaryCCMode>
</Gallery::GyStill>
"""


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for number in range(4, 9):
        (OUT / f"Serial{number}.drx").write_text(template(number), encoding="utf-8", newline="\n")
