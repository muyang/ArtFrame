"""Bounded MP4 metadata inspection. No transcoding or full codec validation."""
import struct
from fastapi import HTTPException

MAX_VIDEO_BYTES = 64 * 1024 * 1024


def boxes(data, start=0, end=None):
    end = len(data) if end is None else end
    count = 0
    while start < end:
        count += 1
        if count > 4096 or end-start < 8:
            raise ValueError('invalid box')
        size, kind = struct.unpack_from('>I4s', data, start)
        header = 8
        if size == 1:
            if end-start < 16:
                raise ValueError('short extended box')
            size = struct.unpack_from('>Q', data, start+8)[0]
            header = 16
        if size == 0:
            size = end-start
        if size < header or start+size > end:
            raise ValueError('invalid box size')
        yield kind, start+header, start+size
        start += size


def child(data, container, kind):
    result = [box for box in boxes(data, container[1], container[2]) if box[0] == kind]
    if len(result) != 1:
        raise ValueError('missing or duplicate box')
    return result[0]


def inspect_mp4(data):
    try:
        top = list(boxes(data))
        if not top or top[0][0] != b'ftyp' or not any(b[0] == b'mdat' and b[2]-b[1] > 0 for b in top):
            raise ValueError('not mp4')
        if any(b[0] == b'moof' for b in top):
            raise ValueError('fragmented mp4 not supported')
        ftyp = top[0]
        brands = [bytes(data[i:i+4]) for i in range(ftyp[1],ftyp[2],4)]
        if not any(b in (b'isom',b'iso2',b'mp41',b'mp42',b'avc1',b'M4V ') for b in brands):
            raise ValueError('unsupported brand')
        movies = [b for b in top if b[0] == b'moov']
        if len(movies) != 1:
            raise ValueError('missing movie')
        videos = []
        for track in boxes(data,movies[0][1],movies[0][2]):
            if track[0] != b'trak':
                continue
            mdia = child(data,track,b'mdia')
            handler = child(data,mdia,b'hdlr')
            if handler[2]-handler[1] < 12:
                raise ValueError('invalid handler')
            kind = bytes(data[handler[1]+8:handler[1]+12])
            if kind not in (b'vide',b'soun'):
                raise ValueError('unsupported track')
            stbl = child(data,child(data,mdia,b'minf'),b'stbl')
            stsd = child(data,stbl,b'stsd')
            if stsd[2]-stsd[1] < 8 or struct.unpack_from('>I',data,stsd[1]+4)[0] != 1:
                raise ValueError('unsupported sample descriptions')
            entries = list(boxes(data,stsd[1]+8,stsd[2]))
            if len(entries) != 1:
                raise ValueError('invalid sample entry')
            entry = entries[0]
            if kind == b'soun':
                if entry[0] != b'mp4a':
                    raise ValueError('unsupported audio codec')
                continue
            if entry[0] not in (b'avc1',b'avc3') or entry[2]-entry[1] < 78:
                raise ValueError('H.264 required')
            width,height = struct.unpack_from('>HH',data,entry[1]+24)
            avcc = [b for b in boxes(data,entry[1]+78,entry[2]) if b[0] == b'avcC']
            if len(avcc) != 1 or avcc[0][2]-avcc[0][1] < 7 or data[avcc[0][1]] != 1 or data[avcc[0][1]+1] not in (66,77,88,100):
                raise ValueError('unsupported H.264 profile')
            mdhd = child(data,mdia,b'mdhd')
            p = mdhd[1]
            if data[p] == 0 and mdhd[2]-p >= 24:
                timescale,duration = struct.unpack_from('>II',data,p+12)
            elif data[p] == 1 and mdhd[2]-p >= 36:
                timescale = struct.unpack_from('>I',data,p+20)[0]
                duration = struct.unpack_from('>Q',data,p+24)[0]
            else:
                raise ValueError('invalid timing')
            seconds = duration/timescale if timescale else 0
            if not 0 < seconds <= 300 or min(width,height) < 16 or max(width,height) > 3840 or width*height > 3840*2160:
                raise HTTPException(422,'video_limits_invalid')
            videos.append((width,height,seconds))
        if len(videos) != 1:
            raise ValueError('exactly one video track required')
        return videos[0]
    except HTTPException:
        raise
    except (ValueError,IndexError,struct.error,OverflowError):
        raise HTTPException(422,'unsupported_video')
