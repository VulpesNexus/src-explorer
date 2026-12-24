"""Read-only DS format5 blocks and explicitly witnessed texture pages.

The 8-byte header gives block count, stride, and palette length, followed by
BGR555 colors, u32 texels, and u16 palette-mode entries. Header arithmetic
alone does not establish page dimensions. decode() retains the independently
measured 256-square car atlas and content-pinned source-qualified object/effect/vehicle banks.
decode_page() requires explicit dimensions and
a source block offset supplied by a verified GPU texture command.
"""
import hashlib
import struct
from ..core import decodecontrol

def layout(data):
    if len(data)<8:raise ValueError('4x4 texture header truncated')
    blocks,stride,count=struct.unpack_from('<HHI',data)
    if stride!=4 or not 1<=blocks<=65535:raise ValueError('4x4 texture block layout unsupported')
    if not 2<=count<=32768:raise ValueError('4x4 palette count outside supported domain')
    start=8+2*count
    if len(data)!=start+6*blocks:raise ValueError('4x4 texture extent does not match header')
    return blocks,count,start

# Exact NTSC-U objects bank: ARM9 02030EDC constructor sets both exponents
# to 4 (128 pixels); DS42 native state joins every texel/index/palette byte.
# This does not qualify other 1024-block files or an observed object draw.
_SMALL_BANKS = {
    '2aa3761adbdbe314c448a52889cc7e529bf21c1faa559454021d6d6f44b7f91e': 'objects',
    # Loader row1 texture globals02116484/02116538 feed particle+20/+24;
    # source02031D50 flags0 selects020314C4 format5/exponents4/4.
    # DS45 joins all424 palette/4096 texel/2048 index bytes in DS42 state.
    # The older02031168/global02116520/24 attribution belongs to bonus.
    'effefdcc9014daf5b4e5f40ddc6bcd90cc04b4516005314d9797876b75dd2293': 'explosion01',
    '49c1203d377da656534210f4af46f8df259170f90796d6d221f7ba93ca5e15c6': 'enemy/compact05',
    'e2835e59f0586f9ab15accf036f56eb46b546dc52946122c36a130e365d1c034': 'enemy/compact06',
    '2c700779e13d93f65c69ead36e79402f6583ae4ad6eaa22d81dae170fa403dd4': 'traffic/bus',
    'daa9d089b220d3c32e01edc55ddd47bc55ab1a4f1240a573be2de55b0ae2652f': 'traffic/camion2',
    'a2eff9cc5ad9007d0c53e2dbadd07a352cd72ea54722bb1518d4b35d9049a0c8': 'traffic/mercedes',
    '095cc921b76071bb63551d5c4f6cb65c785cbc1583a1698bf1673a40cf139414': 'traffic/pickup',
    'f5dbc7534f483c4b79f137d16af1eea7b4c7864caec0ce39697bb7311a358203': 'traffic/taxi',
}

# Exact NTSC-U authored enemy/traffic texture-column identities. Loader
# 0203301C..02033738 joins the60 enemy and24 traffic records to descriptor
# texture/palette fields; selector0 binds format5 with exponents4/4.
# These additional banks are source-qualified only, without a native preload
# or draw witness. The2048-block legend08 bank is deliberately excluded.
_SOURCE_VEHICLE_BANKS = {
    '460d9a5e6aa6effb3cb291ef6cfcb03827c20bafa754e6155754f853536463a6': 'enemy/compact04',
    '49d83e79e0be9e15ac292e140aaadbb18dbafb0209662cac5b2461eb1c134bf1': 'enemy/compact08',
    '224d1b10078b31ddab39f5830018bcfb68eb32621f89178dcfb7dd257153ea12': 'enemy/compact07',
    'e88b72d85a38d575c3b1547961771f2ed87befad198755ef1ae14a81d51533b6': 'enemy/compact09',
    'd1ebf64020bfcea96bcb043076725380cf69c34991b0f109f52b4758e3b14fab': 'enemy/compact10',
    '3b6d9e3ec9479563de20d2186393be82a5226a788b06e4e4dc2131cb7e1b0829': 'enemy/legend01',
    '2b10b4d0ea4a3cab926f5551ad24bdab18986c1bd328f15fe224e95edc72956c': 'enemy/legend06',
    'a4e0c8f185ecb7bf23215d29ae8671a4019d549c7c1ce7f5be478ed518036311': 'enemy/legend06b',
    '207601509491b9646356070d25048cd577a5588dc695e91866d3f5f0aac9a18b': 'enemy/muscle04',
    'ca1025d0a3297987ae7de386369b0f86b3a2954e5fb6589423d022b76ca3f38c': 'enemy/muscle08',
    '970d61a3409f7e725c3bbce6ff630d4832d6c888fce1d81dabaca3e6b2cdbcb2': 'enemy/muscle05',
    'e035f00dd3a4e2f1bd953787b7ad2fb9295029a2722209d0a129e51b9eeaac23': 'enemy/muscle06',
    'c04ae2ce9809c4e0a61e0756abafa47e2d3c2f7b91f88f68feab02f8d7ba2892': 'enemy/muscle07',
    '15f372e00a6ba78caf16d732d568f0c92e6abf2dbfd706f7b6a8f7e4a7188923': 'enemy/muscle09',
    'c75597c1e01d0a4ddd64a74e80e935cf0ffe0195cea755f231ba1e58fe76943f': 'enemy/muscle10',
    '8232485076997593946053d4da5170349288561d59c1881eb78927a49255e219': 'enemy/classic',
    'b484f20ef72c7f4e044e3b78ecec658d45e54900fd58e3527941b5108270b12f': 'enemy/legend03',
    'ec9b5bdadef8b0d68cc235eb3333f886877d4bb969500d69cc8c86cb45ad703c': 'enemy/classicfl',
    '4facf27ee2bdc0bea66e1e6b3eb166eb531ed63d30b08cb972e4cdbeff7a4c46': 'enemy/coupe04',
    '1331053a08d6043b3a1027b654ad6a6b27ca4be8951639b2bc4dc60eaf4a3995': 'enemy/coupe08',
    '1040d809471d151d04b4e2099694a90d7e52308c3c006e504cc408864e29c37c': 'enemy/coupe05',
    'fed7127a7e1912723de2e5c598cba9b16b7189eeeac23da9dd2169ff8933f02a': 'enemy/coupe06',
    'f108c5e2a3887690c30c76ed05f1610a1c4209e894be9b2748604a46fe512c99': 'enemy/coupe07',
    '33d5673e4bc97e9280d043bd3ecc1814547a3be2e5a30a09b89d010db6345c54': 'enemy/coupe09',
    '879308da9a5fa1be9b09f374fc33c6952e56777673498e7bbf342f7918b50a16': 'enemy/coupe10',
    '9a4eaab300e5e90a5b02737bf47ae6d7ee5521776d3ac3c86c086ecb239a2f7c': 'enemy/pickupbl',
    '1306d426550da383d9c2470d9fc742776d6f5b0b460b9a2d5314171a7900ab67': 'enemy/pickupfl',
    '712bbb0e3a015b6a61d655948362b4c6929b0e4b8b4ea311ee0aa743f4e0c0a5': 'enemy/sport04',
    '8192b48fadd8afc58edf17284171a268b5e5eef1e53d2fda07a5f0d093fc215f': 'enemy/sport08',
    'a61fbd96c8e9880112f43944a1c99a714a11ee159e4a4683294aab5c393d541a': 'enemy/sport05',
    'ab0fbccd7ba7845db95cbc15512783218dd4ed65267e25c12b7ae0bae00a03b9': 'enemy/sport06',
    'a7d8978a103389689999497c62d765955c1a8ec5289068e13a34c3a5a56c8bb7': 'enemy/sport07',
    '8714877e4a38004e2b692b8f3fbc6d446611122916a89c5f374c7fcf0908ea58': 'enemy/sport09',
    '6eb27f0e0f71a8c22302216ea20a180aba44796146428a97c82a1bfc9b25b6b3': 'enemy/sport10',
    '012f5a0d187e07d701095df1ff816fa308a8ded276075d68d553d874d18979fc': 'enemy/ovalracer',
    '243af760c153a10ada70f5e4a66b5adc136df1e72bc93de2f9cc22cec67bcb65': 'enemy/legend05',
    '2a9131b9b79ded06cc948a825413a433a9fac71aa032e12ea16867706ed57384': 'enemy/ovalracer2',
    'd4bba232c7a9c8521297f3fd32ffdd974ce27b203868ec62dcb3b325b9b1ae11': 'enemy/super04',
    '098c2f2de7f457e553737a9123afaf3bc175b7c5b1368bb1bf935c26e1b9fd16': 'enemy/super08',
    '69b3cc66a0df57ba40d3b8c692c9435eb468ed9726a502659b07011c7ee0076f': 'enemy/super05',
    '26dcb94e936f0ec5df3589823c264597bf371a5322d6455462ffde988f6bd2a4': 'enemy/super06',
    '6033c42fa0f58bf1b8beba980ce881f7d19e1da60e9cb5a463c9ad377d758738': 'enemy/super07',
    '2cd4ab27edfca00844c93309b9000d7eb24e77b8e62e679953113a7292e560c2': 'enemy/super09',
    'e77139846456e1654e97499f4afdb4cba7d510f9f77f8980fc16d45be18749c4': 'enemy/super10',
    '33140564830d1d37cd3cda6dc3a7494413ac6bc92dc4ee390d0ca7b5a3a93855': 'enemy/legend09',
    'd961ab83ab65cc9e2d16a87e6c0f48cbeda7d3bda7c7e01ae3ed88fdbccf545e': 'enemy/legend04',
    '68e4c89596dd6fe9546db0838ae7784fee64af94de03178171459a7eb543eeee': 'enemy/legend09b',
    '028be56e6112070f1d424bd4418b9ad66fc5077120224b4700c73d3643146263': 'enemy/special02',
    'c5693b2d364bae999b696f9dc29b45cd502e2dc4722a58e9c7f82aed9319359f': 'enemy/euro',
    'de52ee775606d392f38362b927f7b91e3e16e6a16a4748d010e33fa642ca7861': 'enemy/legend04b',
    '097d4dd8928a6daece3907d398b01eac9a462adc2f568edf9740658818531927': 'enemy/special05',
    'b6c0c1c4bd3e8339d6b1eef5316ec80b4e98434f516ccdb9bba7f33413bd4544': 'enemy/hspe24',
    '61d594b52e212e5f14b1d6c8ac5b07bf715e038c7e7698192d1e4976b0671239': 'enemy/hspe25',
    'b1017e637eeaf799cf678f3817b27ef293bc912da38fb3cb03628d91fab42014': 'enemy/compact',
    '87ab4b37eca2a30b87fd74b32d47ffaa2ca97c2a9d16170e41ea6fd3b272d57f': 'traffic/van',
    '14f9319778de2cbed2d06ff6f5c027ae7078dbf94f86dcab8a8b83d38d91ffbc': 'traffic/camion',
    '10d8d89df9788f847cf76111240f02ba95c9791def356e7b2500639fbba6b869': 'traffic/fueltank',
    'a6c69273e40c8ef8829e6e20d97e1e9da9639a7874c156a88cbb51ddd5479938': 'traffic/cbenne',
    '00c750de3d7343f57a54353ec33cdf711459dec454420fd2d49efc5d61d1e9e0': 'traffic/r5',
    '2f38e6a88b00306a5e25dc184d2f3c40b4158ac18df623eb27de3bdc35ad21c0': 'traffic/campingcar',
    '967c03dd6471e0d00d6c6101b05fda1a0f523d8d23029f4b7da1308b81e2cbe9': 'traffic/police',
    '10f681509338a0c5dc914a8be65aff5dada04fbce895d7a686c22c2937a0e063': 'traffic/tuktuk',
    '04569728cb3d7664f7be5801b5be1f876c8519aa70ca9117afdfe466ebd7ee89': 'traffic/tuktuk2',
    '2d9bff181ef03e174a6735d1c0ce758b7bf755e1f9f9d3b240fdd04eae3664b8': 'traffic/policehk',
    'c20d5e2e5ff267491c0789725e2bc2e2a2e5b1a8be706dae4ffcf429ab254066': 'traffic/taxihk',
    '3af0f95b0ef613a83ee99e0791b03058c1bfe6e38ab4408291e1bf545c2f0d70': 'traffic/bushk',
    'fb8fad552168469db26ada795a54fd1b06146eeeca346966ca11fed423307e7f': 'traffic/r5_2',
    '1fe6e9b275e87f306897dd1a339c6c172c00e108546db8cb17f8db50589643a2': 'traffic/mercedes2',
    '671c684a6859b36d99724d01bb2c5dea2ea554500623531094bc95498ce6f5ad': 'traffic/truck',
    '9fad8468bfa299d82902e6006e034e15bf697b98d6328b0b4a234bf7ed72cacb': 'traffic/policefr',
    'd0ca9e089f9be68bf3d73fa8fd04c81a61ee016888c02b7cc0e4dba7361dc9bf': 'traffic/avion',
    '653a0e0b04ac36b7844edab8f3fb0a5b0dec524891168a291a811b8203c14f4f': 'traffic/avion2',
    'a62edf2cd6821f94d16198c606ad58b4ed647f242e4eb6b207adad2d6ad8ff05': 'traffic/shuttle',
}

# Exact NTSC-U effects table0 conditionally loads bonus.4x4 into the
# globals consumed by02031168: format5, S/T exponents4/4 (128 pixels).
# This is a named source binding, without a native preload or draw witness.
_SOURCE_EFFECT_BANKS = {
    '608f1916259ea312a0be95fb6cbe7a8b3f2648c3ea40c68d34b1f0b1d64cbc06': 'effects/bonus',
}

# Vehicle entries: source02034AD8 traffic/enemy loops pass selector0 to02031FC8;
# branch020324A4 binds format5 with exponents4/4 from descriptor+4/+8.
# DS86 independently joins22 typed instances and all preloaded texture bytes.

def standalone_shape(data):
    """Return qualified dimensions and their interpretation, never a square guess."""
    blocks,count,start=layout(data)
    if blocks==4096:
        return 256,256,'Measured standalone car atlas'
    if blocks==1024:
        bank=_SMALL_BANKS.get(hashlib.sha256(data).hexdigest())
        if bank and '/' in bank:
            return 128,128,('Exact %s bank: NTSC-U source vehicle binding and native '
                            'preloaded bytes; vehicle draw and placement unmeasured' % bank)
        if bank:
            return 128,128,('Exact %s bank: NTSC-U source constructor and native '
                            'preloaded bytes; object draw and placement unmeasured' % bank)
        bank=_SOURCE_EFFECT_BANKS.get(hashlib.sha256(data).hexdigest())
        if bank:
            return 128,128,('Exact %s bank: NTSC-U named conditional effect loader and source '
                            'renderer binding; native preload, draw, and placement unmeasured' % bank)
        bank=_SOURCE_VEHICLE_BANKS.get(hashlib.sha256(data).hexdigest())
        if bank:
            return 128,128,('Exact %s bank: NTSC-U named vehicle table and source '
                            'renderer binding; native preload, draw, and placement unmeasured' % bank)
    raise ValueError('4x4 texture dimensions/layout unmeasured')

def decode(data):
    """Decode only a qualified standalone texture arrangement."""
    width,height,note=standalone_shape(data)
    return decode_page(data,width,height)

def decode_page(data,width,height,*,first_block=0,palette_base=0):
    """Decode a bounded page with explicit GPU dimensions and palette base.

    first_block counts source blocks; palette_base counts BGR555 colors.
    The caller supplies the native VRAM-to-file mapping, never guessed here.
    """
    blocks,count,start=layout(data)
    if any(type(n) is not int or n<8 or n>1024 or n&(n-1) for n in (width,height)):
        raise ValueError('4x4 texture dimensions must be DS power-of-two sizes')
    if type(first_block) is not int or first_block<0 or first_block+width*height//16>blocks:
        raise ValueError('4x4 texture page exceeds source blocks')
    if type(palette_base) is not int or not 0<=palette_base<count:
        raise ValueError('4x4 texture palette base outside declared colors')
    return _render(data,width,height,first_block,palette_base,width*height//16)

def block_sheet(data,*,columns=32):
    """Diagnostic blocks in file order; row layout is not a texture witness."""
    blocks,count,start=layout(data)
    if type(columns) is not int or not 1<=columns<=256:
        raise ValueError('4x4 block sheet columns outside preview bounds')
    return _render(data,columns*4,((blocks+columns-1)//columns)*4,0,0,blocks)

def _render(data,width,height,first_block,palette_base,render_blocks):
    blocks,count,start=layout(data)
    palette=struct.unpack_from('<%dH'%count,data,8)
    out=bytearray(width*height*4)
    columns=width//4
    for i in range(render_blocks):
        if not i%256:decodecontrol.poll()
        source=first_block+i
        bits,=struct.unpack_from('<I',data,start+4*source)
        entry,=struct.unpack_from('<H',data,start+4*blocks+2*source)
        base=palette_base+(entry&0x3fff)*2;mode=entry>>14
        needed=4 if mode==2 else 3 if mode==0 else 2
        if base+needed>count:raise ValueError('4x4 block palette reference outside declared colors')
        rgb=[tuple((palette[base+j]>>shift)&31 for shift in (0,5,10)) for j in range(needed)]
        def mix(a,b,div):return tuple((rgb[0][k]*a+rgb[1][k]*b)//div for k in range(3))
        if mode==1:rgb.append(mix(1,1,2))
        elif mode==3:rgb.extend((mix(5,3,8),mix(3,5,8)))
        colors=[bytes((v<<3|v>>2 for v in c))+b'\xff' for c in rgb]
        if mode in (0,1):colors.append(b'\0'*4)
        for y in range(4):
            for x in range(4):
                at=((i//columns*4+y)*width+i%columns*4+x)*4
                out[at:at+4]=colors[(bits>>(2*(y*4+x)))&3]
    return bytes(out),width,height,count
