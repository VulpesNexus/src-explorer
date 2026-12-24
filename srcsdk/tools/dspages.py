"""Bounded DS texture pages from same-stem packed GX display lists.

Legends ARM9 020086dc uploads format5 texels into texture slots 0 and 2,
with the second file range continuing at VRAM 0x40000 after 0x20000 bytes.
The auxiliary index stream occupies slot 1. The preview supplies an explicit
initial palette register; authored GX PAL commands override it. Previous
frame GPU state is not inferred. Garage submission explicitly sets zero;
the first track submission still lacks a complete palette-state proof.
Page dimensions and addresses come from authored TEXIMAGE_PARAM commands,
not an atlas square guess. Each page raster is labeled with
model.dslistgeometry.page_label(), the material name the .lst scene gives
the triangles that select it; that shared name is the whole mesh join.
"""
from dataclasses import dataclass
import os
import posixpath
import struct
from ..core import locator,openable,preview,decodecontrol
from ..model import ds4x4,dsgeometry,dslistgeometry
from ..model.mesh import ALTERNATE,TEXTURED

MAX_BYTES=4*1024*1024
MAX_PIXELS=16*1024*1024

@dataclass(frozen=True)
class Page:
    texture: int
    palette: int
    command_offset: int
    alpha: int=dslistgeometry.OPAQUE_ALPHA

    @property
    def width(self):return 8<<((self.texture>>20)&7)
    @property
    def height(self):return 8<<((self.texture>>23)&7)

    def first_block(self):
        address=(self.texture&65535)*8
        size=self.width*self.height//4
        if address<0x20000 and address+size<=0x20000:return address//4
        if 0x40000<=address and address+size<=0x60000:return (address-0x20000)//4
        raise ValueError('DS format5 page crosses an unsupported VRAM slot')

@dataclass(frozen=True)
class PagesResult:
    tracks: tuple=()
    companion: str=''
    reason: str=''

def pages(data,*,palette_register):
    """Validate the whole contiguous .lst directory and every GX parameter."""
    if not isinstance(data,(bytes,bytearray,memoryview)):
        raise ValueError('DS display-list requires explicit bytes')
    byte_count=data.nbytes if isinstance(data,memoryview) else len(data)
    if not 4<=byte_count<=MAX_BYTES:raise ValueError('DS display-list extent outside preview bounds')
    data=bytes(data)
    count,=struct.unpack_from('<I',data)
    if not 1<=count<=4096 or 4+8*count>len(data):raise ValueError('DS display-list directory is invalid')
    if type(palette_register) is not int or not 0<=palette_register<=0x1fff:raise ValueError('DS initial palette register outside hardware bounds')
    cursor=4+8*count;result={};texture=None;palette=palette_register;begun=False;pixels=0
    for i in range(count):
        decodecontrol.poll()
        attr=None;alpha=dslistgeometry.OPAQUE_ALPHA
        off,size=struct.unpack_from('<II',data,4+8*i)
        if off!=cursor or not size or size%4 or off+size>len(data):raise ValueError('DS display-list records are not bounded and contiguous')
        at=off;end=off+size;cursor=end;next_poll=off
        while at<end:
            if at>=next_poll:
                decodecontrol.poll();next_poll=at+4096
            commands=data[at:at+4];command_offset=at;at+=4
            if any(c not in dsgeometry.PARAMS for c in commands):raise ValueError('DS display list contains an unknown command')
            if at+4*sum(dsgeometry.PARAMS[c] for c in commands)>end:raise ValueError('DS display-list parameters exceed their record')
            for c in commands:
                if c==0x2a:texture=struct.unpack_from('<I',data,at)[0]
                elif c==0x2b:palette=struct.unpack_from('<I',data,at)[0]&0x1fff
                elif c==0x29:attr=struct.unpack_from('<I',data,at)[0]
                elif c==0x40:
                    if struct.unpack_from('<I',data,at)[0]>3:raise ValueError('DS primitive mode outside supported domain')
                    begun=True;alpha=dslistgeometry.polygon_alpha(attr)
                # END is a compatibility dummy; only BEGIN starts assembly.
                # A later vertex can still reference a page after END.
                elif c in dsgeometry.VERTEX_COMMANDS and begun and texture is not None:
                    if texture>>26&7!=5:raise ValueError('DS display list uses an unsupported texture format')
                    key=(texture,palette,alpha)
                    if key not in result:
                        page=Page(texture,palette,command_offset,alpha);pixels+=page.width*page.height
                        if len(result)>=512 or pixels>MAX_PIXELS:raise ValueError('DS texture pages exceed preview budget')
                        result[key]=page
                at+=4*dsgeometry.PARAMS[c]
    if cursor!=len(data):raise ValueError('DS display-list trailing extent is unclaimed')
    if not result:raise ValueError('DS display list has no referenced format5 pages')
    if len(result)>512 or sum(p.width*p.height for p in result.values())>MAX_PIXELS:raise ValueError('DS texture pages exceed preview budget')
    return tuple(result.values())

def _payload(blob,ext):
    from ..codecs import dscontainer
    if len(blob)>MAX_BYTES:raise ValueError('DS companion exceeds the 4 MiB preview limit')
    if blob[:4]==dscontainer.MAGIC_PACKED:
        if len(blob)<12 or struct.unpack_from('<I',blob,8)[0]>MAX_BYTES:raise ValueError('DS decoded companion exceeds the 4 MiB preview limit')
        return dscontainer.parse_packed(blob,ext).payload.data
    return blob

def _source(path):
    loc=locator.parse(str(path))
    if loc.last and loc.last.resolver=='ds-container' and loc.last.key=='payload':loc=loc.parent
    if loc.segments and (len(loc.segments)!=1 or loc.last.resolver!=locator.DISC):raise ValueError('DS page companion requires a direct file or disc member')
    name=loc.last.key if loc.last else loc.host
    stem,sep,ext=name.rpartition('.')
    if not sep or ext.lower() not in ('4x4','lst'):raise ValueError('DS page companion requires a .4x4 or .lst source')
    other=stem+('.lst' if ext.lower()=='4x4' else '.4x4')
    companion=str(loc.parent.child(locator.DISC,other)) if loc.last else other
    return ext.lower(),companion

# Natively witnessed NTSC-U vehicle pairs, keyed by decoded .eff payload hash:
# (page payload hash, same-folder page file, page size, bound lists, label).
# Retained melonDS savestates (DS198, DS203, DS219 and the 2026-12-11
# interstate run) hold every texel word, palette-mode entry and color of the
# page at the drawn TEXIMAGE address and PLTT_BASE (colors from file base 0);
# the .eff covers every unclipped UV multiset of that texture state. Class
# NATIVE_WITNESS: no .eff of another stem covers it too, so the frame alone
# names the mesh. Class NATIVE_PAGE_TABLE_MESH: equally covering meshes of
# other stems exist (bus/bushk, taxi/police, compact04/coupe05); the page is native but the mesh was chosen by the loader table.
# Bound lists have UVs and witnessed triangles. The PAL build's files carry
# the same decoded payload hashes (DS_PAL_PIN_CHECK.json).
NATIVE_WITNESS='native witness'
NATIVE_PAGE_TABLE_MESH='native page, mesh by loader table'
LOADER_TABLE='loader table'
_WITNESSED_VEHICLES={
    '47549064f86ae465e548d2cacb26658a7f0a0c1b0b847cf6d5472d35d4364344':
        ('27f360fe5969c8c8f13a79b1411f1a5b779b184df35fc062b8768fa9cc91ab82','car.4x4',256,(0,1,2,3,4,5,6,7),'cars/car',NATIVE_WITNESS),
    'e680b5f743510e6701d0f900f4b2c2c06637c1490ff1821d06b0a5dd4d29f7b6':
        ('e88b72d85a38d575c3b1547961771f2ed87befad198755ef1ae14a81d51533b6','compact09.4x4',128,(0,),'enemy/compact04_lod',NATIVE_PAGE_TABLE_MESH),
    '396d59f8f2ed9975c917320532817a873da89d7ed977108a833f67e0eeb24c10':
        ('224d1b10078b31ddab39f5830018bcfb68eb32621f89178dcfb7dd257153ea12','compact07.4x4',128,(0,1,2,3,4),'enemy/compact06',NATIVE_WITNESS),
    '3f232cc1b189478d100edaabe1e7aff9f5592d5c1720b42b306a441c7b284274':
        ('2c700779e13d93f65c69ead36e79402f6583ae4ad6eaa22d81dae170fa403dd4','bus.4x4',128,(0,),'traffic/bus',NATIVE_PAGE_TABLE_MESH),
    '9d48bd06afa6e36752df0bc5c95dee96de8f270005d348d65b7731caacb4e429':
        ('daa9d089b220d3c32e01edc55ddd47bc55ab1a4f1240a573be2de55b0ae2652f','camion2.4x4',128,(0,1,2),'traffic/camion2',NATIVE_WITNESS),
    '9c23ca3633d4c83ee57fa741abd7e3b6a5626d61aa18880fa962670b60b7cbfc':
        ('daa9d089b220d3c32e01edc55ddd47bc55ab1a4f1240a573be2de55b0ae2652f','camion2.4x4',128,(0,),'traffic/camion2_lod2',NATIVE_WITNESS),
    'ed53fca8f5a5ed73368a63293def6b43fdbedc94546c8c3064495a79f8ab83c0':
        ('a2eff9cc5ad9007d0c53e2dbadd07a352cd72ea54722bb1518d4b35d9049a0c8','mercedes.4x4',128,(0,),'traffic/mercedes',NATIVE_WITNESS),
    '5cf9c4b3fc3653206efcb61b859d9246be7b8fe58ab4cee4c38bfdef4cb4b763':
        ('a2eff9cc5ad9007d0c53e2dbadd07a352cd72ea54722bb1518d4b35d9049a0c8','mercedes.4x4',128,(0,),'traffic/mercedes_lod2',NATIVE_WITNESS),
    '2609f6e02926562dabc60a34ac19b5ad7995f5d9282fc3badf01f3ea6b308ac3':
        ('095cc921b76071bb63551d5c4f6cb65c785cbc1583a1698bf1673a40cf139414','pickup.4x4',128,(0,),'traffic/pickup_lod2',NATIVE_WITNESS),
    '9e5e3f17638d6d36df9121d20fff26f78baf4688b9125db08b882b8146a879ac':
        ('f5dbc7534f483c4b79f137d16af1eea7b4c7864caec0ce39697bb7311a358203','taxi.4x4',128,(0,),'traffic/taxi',NATIVE_PAGE_TABLE_MESH),
}
# Vehicle file tables of the two held Legends DS builds, decoded statically
# (DS_VEHICLE_TABLES_V2.json): identical rows in NTSC-U NTR-ABOE-USA (arm9
# sha256 a85cdb1c...a3) and PAL NTR-ABOP-EUR (dd5f5e5e...f1, every address
# 0x1C higher). NTSC-U addresses:
# player 0x0207AAEC (75 records of high .eff, .eff, .4x4, .ttx),
# enemy 0x0207D06C (60 records) and traffic 0x0207EE6C (24 records) of
# .eff, _lod.eff, .4x4, _lod2.eff; the loader loop at 0x020333DC walks all
# 84 enemy+traffic records and matches opponent slot bytes minus 100. Each
# entry: mesh files > page file. The draw path 0x02031FC8 builds a format5,
# texcoord-mode-1, clamp (repeat/flip/color-0 clear) descriptor: 256 square
# for player records, 128 square for enemy and traffic records.
_LOADER_TABLE_TEXT={
    'player':('car_high.eff,car.eff>car.4x4;heavyspecial22_high.eff,heavyspecial22.eff>heavyspecial22.4x4;nheav'
        'yspecial23_high.eff,nheavyspecial23.eff>nheavyspecial23.4x4;heavyspecial24_high.eff,heavyspecial'
        '24.eff>heavyspecial24.4x4;muscle10_high.eff,muscle10.eff>muscle10.4x4;super7_high.eff,super7.eff'
        '>super7.4x4;super10_high.eff,super10.eff>super10.4x4;sport10_high.eff,sport10.eff>sport10.4x4;sp'
        'ort7_high.eff,sport7.eff>sport7.4x4;compact5_high.eff,compact5.eff>compact5.4x4;classic_high.eff'
        ',classic.eff>classic.4x4;copcar_high.eff,copcar.eff>copcar.4x4;muscle5_high.eff,muscle5.eff>musc'
        'le5.4x4;muscle9_high.eff,muscle9.eff>muscle9.4x4;muscle4_high.eff,muscle4.eff>muscle4.4x4;muscle'
        '7_high.eff,muscle7.eff>muscle7.4x4;muscle8_high.eff,muscle8.eff>muscle8.4x4;sport6_high.eff,spor'
        't6.eff>sport6.4x4;ovalracer_high.eff,ovalracer.eff>ovalracer.4x4;sport5_high.eff,sport5.eff>spor'
        't5.4x4;heavyspecial25_high.eff,heavyspecial25.eff>heavyspecial25.4x4; , > ; , > ;super5_high.eff'
        ',super5.eff>super5.4x4;heavy5_high.eff,heavy5.eff>heavy5.4x4;heavy8_high.eff,heavy8.eff>heavy8.4'
        'x4;heavy9_high.eff,heavy9.eff>heavy9.4x4;compact8_high.eff,compact8.eff>compact8.4x4;compact7_hi'
        'gh.eff,compact7.eff>compact7.4x4;firetruck_high.eff,firetruck.eff>firetruck.4x4;heavy1_high.eff,'
        'heavy1.eff>heavy1.4x4;heavy10_high.eff,heavy10.eff>heavy10.4x4;compact10_high.eff,compact10.eff>'
        'compact10.4x4;gangsta_high.eff,gangsta.eff>gangsta.4x4;gangsta_high.eff,gangsta.eff>gangstafl.4x'
        '4;gangsta_high.eff,gangsta.eff>gangstabo.4x4;compact6_high.eff,compact6.eff>compact6.4x4;muscle6'
        '_high.eff,muscle6.eff>muscle6.4x4;uscopcar2_high.eff,uscopcar2.eff>uscopcar2.4x4;heavy6_high.eff'
        ',heavy6.eff>heavy6.4x4;heavy2_high.eff,heavy2.eff>heavy2.4x4;heavy7_high.eff,heavy7.eff>heavy7.4'
        'x4;compact9_high.eff,compact9.eff>compact9.4x4;sport9_high.eff,sport9.eff>sport9.4x4;sport4_high'
        '.eff,sport4.eff>sport4.4x4;sport8_high.eff,sport8.eff>sport8.4x4;coupe7_high.eff,coupe7.eff>coup'
        'e7.4x4;coupe8_high.eff,coupe8.eff>coupe8.4x4;coupe9_high.eff,coupe9.eff>coupe9.4x4;coupe4_high.e'
        'ff,coupe4.eff>coupe4.4x4;coupe5_high.eff,coupe5.eff>coupe5.4x4;coupe6_high.eff,coupe6.eff>coupe6'
        '.4x4;coupe10_high.eff,coupe10.eff>coupe10.4x4;super4_high.eff,super4.eff>super4.4x4;super6_high.'
        'eff,super6.eff>super6.4x4;super8_high.eff,super8.eff>super8.4x4;super9_high.eff,super9.eff>super'
        '9.4x4;legend1_high.eff,legend1.eff>legend1.4x4;jmuscle_high.eff,jmuscle.eff>jmuscle.4x4;heavyspe'
        'cial23_high.eff,heavyspecial23.eff>heavyspecial23.4x4;legend5_high.eff,legend5.eff>legend5.4x4;p'
        'ickupfl_high.eff,pickupfl.eff>pickupblack.4x4;legend8_high.eff,legend8.eff>legend8.4x4;legend9_h'
        'igh.eff,legend9.eff>legend9.4x4;special2_high.eff,special2.eff>special2.4x4;coupecop_high.eff,co'
        'upecop.eff>coupecop.4x4;cop04_high.eff,cop04.eff>cop04.4x4;supercop_high.eff,supercop.eff>superc'
        'op.4x4;heavy3_high.eff,heavy3.eff>heavy3.4x4;heavy4_high.eff,heavy4.eff>heavy4.4x4;gangsta_high.'
        'eff,gangsta.eff>gangstafl.4x4;classicfl_high.eff,classicfl.eff>classicfl.4x4;pickupfl_high.eff,p'
        'ickupfl.eff>pickupfl.4x4;ovalracer2_high.eff,ovalracer2.eff>ovalracer2.4x4;legend9_high.eff,lege'
        'nd9.eff>legend9b.4x4'),
    'enemy':('compact04.eff,compact04_lod.eff,compact04_lod2.eff>compact04.4x4;compact05.eff,compact05_lod.eff'
        ',compact05_lod2.eff>compact08.4x4;compact05.eff,compact05_lod.eff,compact05_lod2.eff>compact05.4'
        'x4;compact06.eff,compact06_lod.eff,compact06_lod2.eff>compact06.4x4;compact06.eff,compact06_lod.'
        'eff,compact06_lod2.eff>compact07.4x4;compact04.eff,compact04_lod.eff,compact04_lod2.eff>compact0'
        '9.4x4;compact05.eff,compact05_lod.eff,compact05_lod2.eff>compact10.4x4;compact06.eff,compact06_l'
        'od.eff,compact06_lod2.eff>legend01.4x4;legend06.eff,legend06_lod.eff,legend06_lod2.eff>legend06.'
        '4x4;legend06.eff,legend06_lod.eff,legend06_lod2.eff>legend06b.4x4;muscle04.eff,muscle04_lod.eff,'
        'muscle04_lod2.eff>muscle04.4x4;sport05.eff,sport05_lod.eff,sport05_lod2.eff>muscle08.4x4;muscle0'
        '4.eff,muscle04_lod.eff,muscle04_lod2.eff>muscle05.4x4;muscle06.eff,muscle06_lod.eff,muscle06_lod'
        '2.eff>muscle06.4x4;muscle07.eff,muscle07_lod.eff,muscle07_lod2.eff>muscle07.4x4;muscle04.eff,mus'
        'cle04_lod.eff,muscle04_lod2.eff>muscle09.4x4;muscle04.eff,muscle04_lod.eff,muscle04_lod2.eff>mus'
        'cle10.4x4;classic.eff,classic_lod.eff,classic_lod2.eff>classic.4x4;muscle07.eff,muscle07_lod.eff'
        ',muscle07_lod2.eff>legend03.4x4;classic.eff,classic_lod.eff,classic_lod2.eff>classicfl.4x4;coupe'
        '04.eff,coupe04_lod.eff,coupe04_lod2.eff>coupe04.4x4;coupe05.eff,coupe05_lod.eff,coupe05_lod2.eff'
        '>coupe08.4x4;coupe05.eff,coupe05_lod.eff,coupe05_lod2.eff>coupe05.4x4;coupe04.eff,coupe04_lod.ef'
        'f,coupe04_lod2.eff>coupe06.4x4;coupe05.eff,coupe05_lod.eff,coupe05_lod2.eff>coupe07.4x4;coupe04.'
        'eff,coupe04_lod.eff,coupe04_lod2.eff>coupe09.4x4;coupe05.eff,coupe05_lod.eff,coupe05_lod2.eff>co'
        'upe10.4x4;pickupfl.eff,pickupfl_lod.eff,pickupfl_lod2.eff>pickupbl.4x4;legend08.eff,legend08_lod'
        '.eff,legend08_lod2.eff>legend08.4x4;pickupfl.eff,pickupfl_lod.eff,pickupfl_lod2.eff>pickupfl.4x4'
        ';sport04.eff,sport04_lod.eff,sport04_lod2.eff>sport04.4x4;sport05.eff,sport05_lod.eff,sport05_lo'
        'd2.eff>sport08.4x4;sport05.eff,sport05_lod.eff,sport05_lod2.eff>sport05.4x4;sport05.eff,sport05_'
        'lod.eff,sport05_lod2.eff>sport06.4x4;sport04.eff,sport04_lod.eff,sport04_lod2.eff>sport07.4x4;sp'
        'ort04.eff,sport04_lod.eff,sport04_lod2.eff>sport09.4x4;sport05.eff,sport05_lod.eff,sport05_lod2.'
        'eff>sport10.4x4;ovalracer.eff,ovalracer_lod.eff,ovalracer_lod2.eff>ovalracer.4x4;super04.eff,sup'
        'er04_lod.eff,super04_lod2.eff>legend05.4x4;ovalracer.eff,ovalracer_lod.eff,ovalracer_lod2.eff>ov'
        'alracer2.4x4;super04.eff,super04_lod.eff,super04_lod2.eff>super04.4x4;super06.eff,super06_lod.ef'
        'f,super06_lod2.eff>super08.4x4;super05.eff,super05_lod.eff,super05_lod2.eff>super05.4x4;super06.'
        'eff,super06_lod.eff,super06_lod2.eff>super06.4x4;sport05.eff,sport05_lod.eff,sport05_lod2.eff>su'
        'per07.4x4;super06.eff,super06_lod.eff,super06_lod2.eff>super09.4x4;super05.eff,super05_lod.eff,s'
        'uper05_lod2.eff>super10.4x4;sport05.eff,sport05_lod.eff,sport05_lod2.eff>legend09.4x4;legend04.e'
        'ff,legend04_lod.eff,legend04_lod2.eff>legend04.4x4;sport05.eff,sport05_lod.eff,sport05_lod2.eff>'
        'legend09b.4x4;coupe04.eff,coupe04_lod.eff,coupe04_lod2.eff>special02.4x4;super06.eff,super06_lod'
        '.eff,super06_lod2.eff>euro.4x4;legend04.eff,legend04_lod.eff,legend04_lod2.eff>legend04b.4x4;leg'
        'end06.eff,legend06_lod.eff,legend06_lod2.eff>special05.4x4;hspe24.eff,hspe24_lod.eff,hspe24_lod2'
        '.eff>hspe24.4x4;hspe24.eff,hspe24_lod.eff,hspe24_lod2.eff>hspe25.4x4;compact.eff,compact_lod.eff'
        ',compact_lod2.eff>compact.4x4;compact.eff,compact_lod.eff,compact_lod2.eff>compact.4x4;compact.e'
        'ff,compact_lod.eff,compact_lod2.eff>compact.4x4;compact.eff,compact_lod.eff,compact_lod2.eff>com'
        'pact.4x4'),
    'traffic':('van.eff,van_lod.eff,van_lod2.eff>van.4x4;taxi.eff,taxi_lod.eff,taxi_lod2.eff>taxi.4x4;camion.eff'
        ',camion_lod.eff,camion_lod2.eff>camion.4x4;fueltank.eff,fueltank_lod.eff,fueltank_lod2.eff>fuelt'
        'ank.4x4;cbenne.eff,cbenne_lod.eff,cbenne_lod2.eff>cbenne.4x4;bus.eff,bus_lod2.eff>bus.4x4;r5.eff'
        ',r5_lod.eff,r5_lod2.eff>r5.4x4;campingcar.eff,campingcar_lod2.eff>campingcar.4x4;pickup.eff,pick'
        'up_lod.eff,pickup_lod2.eff>pickup.4x4;police.eff,police_lod.eff,police_lod2.eff>police.4x4;tuktu'
        'k.eff,tuktuk_lod.eff,tuktuk_lod2.eff>tuktuk.4x4;tuktuk2.eff,tuktuk2_lod.eff,tuktuk2_lod2.eff>tuk'
        'tuk2.4x4;police.eff,police_lod.eff,police_lod2.eff>policehk.4x4;taxi.eff,taxi_lod.eff,taxi_lod2.'
        'eff>taxihk.4x4;bushk.eff,bushk_lod2.eff>bushk.4x4;r5.eff,r5_lod.eff>r5_2.4x4;mercedes.eff,merced'
        'es_lod.eff,mercedes_lod2.eff>mercedes.4x4;mercedes.eff,mercedes_lod.eff,mercedes_lod2.eff>merced'
        'es2.4x4;truck.eff,truck_lod.eff,truck_lod2.eff>truck.4x4;camion2.eff,camion2_lod.eff,camion2_lod'
        '2.eff>camion2.4x4;police.eff,police_lod.eff,police_lod2.eff>policefr.4x4;avion.eff>avion.4x4;avi'
        'on.eff>avion2.4x4;shuttle.eff>shuttle.4x4'),
}
VEHICLE_PAGE_LABEL='Vehicle page — 256×256'
_PINNED_ARM9={
    'a85cdb1c0c6880e84b55f70c3a7d7fcde964543e88ec7b71640eb129062508a3':'NTSC-U NTR-ABOE-USA',
    'dd5f5e5e764d723c779ef2aacee241d9a463e5f92cfd3dedd6ce66a2100f98f1':'PAL NTR-ABOP-EUR',
}
WRAP_ATTRIBUTE=dslistgeometry.WRAP_ATTRIBUTE

def vehicle_page_label(size,source=NATIVE_WITNESS):
    if source==EFFECT_TABLE:return 'Effect page — %d×%d'%(size,size)
    if source==LOADER_TABLE:return 'Vehicle page (loader table) — %d×%d'%(size,size)
    if source==NATIVE_PAGE_TABLE_MESH:return 'Vehicle page (native page, mesh by loader table) — %d×%d'%(size,size)
    return 'Vehicle page — %d×%d'%(size,size)

_BUILD_CACHE={}

def build_of(path):
    """The pinned Legends DS build a file belongs to, or None.

    A loose file is placed by the .srcsdk/rom-regions/arm9.bin of the build
    folder above it; a member of a .nds image by the ARM9 range its header
    names. The digest must be one of _PINNED_ARM9.
    """
    import hashlib
    loc=locator.parse(str(path))
    try:
        if loc.segments:
            host=loc.host
            if host in _BUILD_CACHE:return _BUILD_CACHE[host]
            with open(host,'rb') as handle:
                head=handle.read(0x30)
                offset,_,_,size=struct.unpack_from('<IIII',head,0x20)
                if not 0<size<=4*1024*1024:return None
                handle.seek(offset);arm9=handle.read(size)
            key=host
        else:
            folder=os.path.dirname(os.path.abspath(str(path)))
            arm9=None
            for _ in range(6):
                candidate=os.path.join(folder,'.srcsdk','rom-regions','arm9.bin')
                if os.path.isfile(candidate):
                    key=candidate
                    if key in _BUILD_CACHE:return _BUILD_CACHE[key]
                    if os.path.getsize(candidate)>4*1024*1024:return None
                    with open(candidate,'rb') as handle:arm9=handle.read()
                    break
                folder=os.path.dirname(folder)
            if arm9 is None:return None
    except (OSError,struct.error):
        return None
    _BUILD_CACHE[key]=_PINNED_ARM9.get(hashlib.sha256(arm9).hexdigest())
    return _BUILD_CACHE[key]

def loader_table():
    """Decoded ARM9 vehicle table rows: (class, folder, mesh files, page file, page size)."""
    folders={'player':'cars','enemy':'enemy','traffic':'traffic'}
    rows=[]
    for key in ('player','enemy','traffic'):
        for entry in _LOADER_TABLE_TEXT[key].split(';'):
            meshes,page=entry.split('>')
            rows.append((key,folders[key],tuple(meshes.split(',')),page,256 if key=='player' else 128))
    return tuple(rows)

def _table_pages(folder,name):
    """The pages the table gives this mesh, in the table's own order."""
    return list(dict.fromkeys((page,size) for key,f,meshes,page,size in loader_table()
                              if f==folder and name.lower() in meshes))

#: The effect files' pages. The loader's table at 0x0207A3EC (NTSC-U ARM9, 14
#: records of a 64-byte mesh path and a 64-byte page path, walked at
#: 0x02032DB8) names a page for `bonus`, `explosion01` and `grass`; the rest
#: are given one of those three where they are drawn. 0x02030EDC draws
#: `objects` with the page of `grass`, 0x020310C0 draws `bonus` with its own,
#: and 0x02031834 every explosion, blast and spark with `explosion01`'s. All
#: three pages are 128 square. `wheel`, `hood` and `door` are pieces off the
#: player's car: the same routine takes page and palette from the car's own
#: record (0x02031DC0..0x02031DDC) and flags them for a 256-square page, so
#: which one is whichever car was being driven. The first car's is worn here.
EFFECT_PAGES={
    'bonus':('bonus.4x4',128),'grass':('objects.4x4',128),'objects':('objects.4x4',128),
    'explosion01':('explosion01.4x4',128),'explosion02':('explosion01.4x4',128),
    'explosion03':('explosion01.4x4',128),'sparksa':('explosion01.4x4',128),
    'sparksb':('explosion01.4x4',128),'b_expa':('explosion01.4x4',128),
    'b_expb':('explosion01.4x4',128),'b_expc':('explosion01.4x4',128),
    'wheel':('../cars/car.4x4',256),'hood':('../cars/car.4x4',256),
    'door':('../cars/car.4x4',256),
}
EFFECT_TABLE='effect drawing code'
MODEL_FOLDERS=('cars','enemy','traffic','effects')

def model_folders(parent,filename):
    """The game folders this mesh can come from, by its own folder's name or,
    for a file taken out of the game, by its name in the game's tables."""
    if parent.lower() in MODEL_FOLDERS:return (parent.lower(),)
    name=filename.lower();stem=name.rsplit('.',1)[0]
    found=dict.fromkeys(f for _key,f,meshes,_page,_size in loader_table() if name in meshes)
    if stem in EFFECT_PAGES:found['effects']=None
    return tuple(found)

@dataclass(frozen=True)
class VehicleResult:
    """`tracks` holds one page per livery, the one the scene wears first."""
    scene: object=None
    tracks: tuple=()
    reason: str=''
    source: str=''
    #: How many lists stayed unbound only because their UVs leave the page.
    clamped: int=0

    @property
    def track(self):
        return self.tracks[0] if self.tracks else None

def vehicle_scene_for(path,model,*,clamp_supported=False):
    """A vehicle's lists wearing the page the evidence names, or a reason.

    The game's loader table pairs every vehicle mesh with its pages, and it is
    the same table in both held builds, so a mesh in `cars`, `enemy` or
    `traffic` wears the pages the table names beside it, whether or not the
    folder still has the ARM9 the table was read from. A mesh with several is
    a vehicle with several liveries: `tracks` holds them in the table's order,
    and the first is worn. NATIVE_WITNESS and NATIVE_PAGE_TABLE_MESH mark a
    page that retained native frames drew; a witnessed mesh the table does not
    name wears that page alone, on the witnessed lists.

    All are clamp pages: the scene declares ``material_wrap`` = {material:
    ('clamp', 'clamp')}, with modes 'repeat', 'mirror' or 'clamp' per axis.
    Lists whose UVs leave the page stay unbound unless the consumer passes
    clamp_supported=True, and a triangle with a vertex submitted before any
    TEXCOORD stays unbound.
    """
    import hashlib
    from ..model.mesh import Mesh,Scene,Triangle
    payload=getattr(model,'payload',model);geometry=getattr(payload,'geometry',None)
    if geometry is None:return VehicleResult(reason='No DS vehicle geometry')
    try:
        loc=locator.parse(str(path))
        if loc.last and loc.last.resolver=='ds-container' and loc.last.key=='payload':loc=loc.parent
        name=loc.last.key if loc.last else loc.host
        stem,sep,ext=name.rpartition('.')
        if ext.lower()!='eff':return VehicleResult(reason='DS vehicle page requires the .eff geometry file')
        base=name.replace('\\','/').rsplit('/',1)
        filename=base[-1]
        folders=model_folders(base[0].rsplit('/',1)[-1] if len(base)==2 else '',filename)
        if len(folders)>1:
            return VehicleResult(reason='The game has a vehicle by this name in %s, each with pages of its own; put the file in a folder named like the one it came from'%' and in '.join(folders))
        folder=folders[0] if folders else ''
        build=build_of(path)
        label='%s/%s'%(folder,filename.rsplit('.',1)[0])
        lists=None
        effect=EFFECT_PAGES.get(filename.rsplit('.',1)[0].lower()) if folder=='effects' else None
        pages=[effect] if effect else _table_pages(folder,filename)
        pair=_WITNESSED_VEHICLES.get(hashlib.sha256(payload.data).hexdigest())
        if pair is not None and not pages:
            pages=[(pair[1],pair[2])];lists=pair[3];label=pair[4]
        if not pages:
            return VehicleResult(reason='The game\'s vehicle table does not name this mesh, so nothing says which page it wears')
        held=[(p,s,where) for p,s in pages for where in (_beside(loc,p),) if where]
        if not held:
            return VehicleResult(reason='This vehicle wears %s, which the game keeps beside it, and that file is not here'%' or '.join(p for p,_ in pages))
        page_name,size,companion=held[0]
        got=openable.read(companion,limit=MAX_BYTES+1)
        if got.problem:return VehicleResult(reason='DS vehicle page unavailable: '+got.problem)
        texture_data=_payload(got.blob,'.4x4')
        source=EFFECT_TABLE if effect else LOADER_TABLE
        if pair is not None and pair[1]==page_name and hashlib.sha256(texture_data).hexdigest()==pair[0]:
            source=pair[5]
        blocks,_,_=ds4x4.layout(texture_data)
        rgba,w,h,n=ds4x4.decode_page(texture_data,size,size)
    except (OSError,ValueError,TypeError,IndexError) as exc:
        return VehicleResult(reason='DS vehicle page could not be decoded: '+str(exc))
    material=vehicle_page_label(size,source)
    uv_lists={k for k,item in enumerate(geometry.lists) if item.mesh.uvs}
    wanted=uv_lists if lists is None else set(lists)&uv_lists
    inside={k for k in uv_lists if all(0<=c<=size for uv in geometry.lists[k].mesh.uvs[0] for c in uv)}
    bound_lists=wanted if clamp_supported else wanted&inside
    if not bound_lists:
        return VehicleResult(reason='%s lists leave the clamped page and no consumer declared clamp support; left unbound'%label,source=source,clamped=len(wanted))
    scene=Scene(name='DS vehicle %s'%label)
    unwritten=0
    header=dsgeometry.model_header(payload.data)
    pieces={} if effect else dsgeometry.vehicle_pieces(payload.data)
    frames=sum(item.offset in header.frames for item in geometry.lists) if header else 0
    for k,item in enumerate(geometry.lists):
        mesh=item.mesh;bound=k in bound_lists
        written=getattr(item,'triangle_uv_written',None) or (True,)*len(mesh.triangles)
        tris=[]
        for t,ok in zip(mesh.triangles,written):
            tris.append(Triangle(t.a,t.b,t.c,0 if bound and ok else None))
            unwritten+=bool(bound and not ok)
        out=Mesh(name=mesh.name,vertices=list(mesh.vertices),triangles=tris,
                 normals=list(mesh.normals),uvs=[[(u/float(size),v/float(size)) for u,v in mesh.uvs[0]]] if bound else [],
                 colors=list(mesh.colors),materials=[material] if bound else [])
        if not effect:
            dsgeometry.place_vehicle(scene,out,item.offset,pieces)
            continue
        group,frame=_effect_part(header,item.offset,k)
        scene.place(scene.add_mesh(out),label=mesh.name,extras={'srcsdk.group':group},
                    mesh_extras=frame)
    setattr(scene,WRAP_ATTRIBUTE,{material:('clamp','clamp')})
    unwritten_note=' %d triangles with a vertex submitted before any TEXCOORD stay unbound.'%unwritten if unwritten else ''
    said=build or 'Legends DS'
    if effect:
        note=_effect_note(page_name,size,frames)
    elif source!=LOADER_TABLE:
        note=_witness_note(page_name,said,label,source)
    else:
        note=_table_note(page_name,said,size,blocks)
    several=len(held)>1
    tracks=[preview.ImageTrack(material,width=w,height=h,rgba=rgba,note=note+unwritten_note,
                               material=material if several else None,paint=0 if several else None,
                               title='Livery 1 (%s)'%page_name.rsplit('.',1)[0] if several else '')]
    for k,(other,side,where) in enumerate(held[1:],1):
        tracks.append(preview.ImageTrack('Livery %d (%s) — %d×%d'%(k+1,other.rsplit('.',1)[0],side,side),
            width=side,height=side,rgba=lambda where=where,side=side:_page_rgba(where,side),
            note=(_witness_note(other,said,label,pair[5]) if pair is not None and pair[1]==other
                  else _table_note(other,said,side))+unwritten_note,material=material,paint=k,
            title='Livery %d (%s)'%(k+1,other.rsplit('.',1)[0])))
    return VehicleResult(scene,tuple(tracks),source=source,clamped=len(wanted-bound_lists))


def _effect_part(header,offset,index):
    """`(group, mesh extras)` for one list of an effect model.

    The game draws an animated one a frame at a time, so the frames after the
    first are marked as its alternates and a viewer starts on the first.
    """
    if header is None:
        return 'part %d'%(index+1),None
    if offset in header.frames:
        n=header.frames.index(offset)+1
        return 'frame %d'%(n+1),{ALTERNATE:'later frames'}
    if header.animated:
        return 'frame 1',None
    if offset==header.shadow:
        return 'shadow',{'srcsdk.object_role':'shadow',TEXTURED:False}
    return 'part %d'%(index+1),None


def _effect_note(page_name,size,frames):
    whose=(' It is a piece off the player\'s car and wears the page of the car being driven; the first car\'s is shown.'
           if size==256 else '')
    return ('%s, %d-square clamp page, file palette from base 0: the page the game sets before it draws this effect.%s%s'
            %(page_name.rsplit('/',1)[-1],size,whose,' %d frames, drawn one at a time.'%(frames+1) if frames else ''))


def _beside(loc,name):
    """The address of a file in the same folder, or '' when it is not there."""
    if not loc.last:
        path=os.path.normpath(os.path.join(os.path.dirname(loc.host),name))
        return path if os.path.isfile(path) else ''
    key=loc.last.key.replace('\\','/')
    path=str(loc.parent.child(locator.DISC,posixpath.normpath('/'.join(key.split('/')[:-1]+[name]))))
    return path if not openable.read(path,limit=16).problem else ''


def _table_note(page_name,build,size,blocks=None):
    extra=' The descriptor samples the first %d of the file\'s %d blocks.'%(size*size//16,blocks) if blocks not in (None,size*size//16) else ''
    return '%s: decoded from the %s ARM9 loader table (consistent with 8 native pairs, 5 of them independently unique), %d-square clamp descriptor, file palette from base 0; no native witness for this vehicle.%s'%(page_name,build,size,extra)


def _witness_note(page_name,build,label,source):
    if source==NATIVE_WITNESS:
        return '%s, file palette from base 0, as retained native frames drew it with %s (the frame alone names the mesh). Placement and lighting are not applied.'%(page_name,label)
    return '%s, file palette from base 0: retained native frames drew this page, and the %s loader table names %s as the mesh that wears it (equally covering meshes of other stems exist).'%(page_name,build,label)


def _page_rgba(path,size):
    """One livery's pixels, read when somebody looks at it."""
    got=openable.read(path,limit=MAX_BYTES+1)
    if got.problem:raise ValueError(got.problem)
    return ds4x4.decode_page(_payload(got.blob,'.4x4'),size,size)[0]


def declare_clamp_consumer(path,model,previews):
    """For a consumer that samples ``material_wrap`` clamp correctly.

    The codec preview binds vehicle pages with clamp_supported=False, so
    lists whose UVs leave a clamped page stay unbound for every consumer by
    default (exporters included). A consumer that honors clamp calls this
    with its opened previews dict; when the default refused only for clamp,
    the clamp-supporting scene and page replace it in place, and the
    payload's *vehicle page* field and note are rewritten from the same
    result. A caller that shows an outline built before this call rebuilds
    it. Returns True when it changed anything.
    """
    current=previews.get(preview.SCENE)
    vehicle=getattr(getattr(model,'payload',model),'vehicle',None)
    if vehicle is None and current is not None and str(getattr(current,'name','')).startswith('DS vehicle'):
        return False
    # A model of which only some lists fit was drawn half textured until
    # 2026-12-23: its scene was there, so nothing asked for the others.
    if vehicle is not None and not vehicle.clamped:
        return False
    result=vehicle_scene_for(path,model,clamp_supported=True)
    if result.scene is None:
        return False
    payload=getattr(model,'payload',model)
    if hasattr(payload,'fields'):
        from ..codecs import dscontainer
        dscontainer.apply_vehicle_result(payload,result)
    previews[preview.SCENE]=result.scene
    own={t.label for t in result.tracks}
    previews[preview.IMAGE]=list(result.tracks)+[t for t in previews.get(preview.IMAGE,[]) if getattr(t,'label','') not in own]
    return True


def faded(rgba,alpha):
    """A page with a polygon alpha of ``alpha`` of 31 worked into its texels."""
    out=bytearray(rgba)
    out[3::4]=bytes(a*alpha//dslistgeometry.OPAQUE_ALPHA for a in out[3::4])
    return bytes(out)


def pages_for(path,model,*,palette_register=0):
    """Shared native/SDK preview, with bounded same-stem companion reads."""
    companion=''
    try:
        ext,companion=_source(path)
        got=openable.read(companion,limit=MAX_BYTES+1)
        if got.problem:return PagesResult(companion=companion,reason='DS page companion unavailable: '+got.problem)
        blob=_payload(got.blob,'.lst' if ext=='4x4' else '.4x4')
        own=getattr(model,'payload',model).data
        texture_data,lst=(own,blob) if ext=='4x4' else (blob,own)
        tracks=[]
        for page in pages(lst,palette_register=palette_register):
            rgba,w,h,n=ds4x4.decode_page(texture_data,page.width,page.height,first_block=page.first_block(),palette_base=page.palette*8)
            address=(page.texture&65535)*8
            note='Dimensions and address from the same-stem GX display list. Colors from the file palette (initial register %d). The list geometry wears this page under the same name; game lighting and animated UV scrolling are not applied.'%palette_register
            if page.alpha!=dslistgeometry.OPAQUE_ALPHA:
                rgba=faded(rgba,page.alpha)
                note+=' The list draws this page with a polygon alpha of %d of 31, which the picture carries.'%page.alpha
            tracks.append(preview.ImageTrack(dslistgeometry.page_label(address,w,h,page.palette,page.alpha),width=w,height=h,rgba=rgba,note=note))
        return PagesResult(tuple(tracks),companion)
    except (OSError,ValueError,TypeError,IndexError) as exc:
        return PagesResult(companion=companion,reason='DS texture pages could not be decoded: '+str(exc))
