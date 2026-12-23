"""OCG API 11.0 bindings. Run one duel at a time in each worker process."""
import ctypes as C
import gzip
import json
import os
import random
import struct
from pathlib import Path

ROOT=Path(__file__).resolve().parent
LIB=os.environ.get('OCGCORE_LIB',str(ROOT/'native/libocgcore.so'))
SCRIPTS=Path(os.environ.get('CARD_SCRIPTS',ROOT/'native/scripts'))
U8,U16,U32,U64,I,P,S=C.c_uint8,C.c_uint16,C.c_uint32,C.c_uint64,C.c_int32,C.c_void_p,C.c_char_p
class Card(C.Structure):
    _fields_=list(zip('code alias sets type level attribute race atk defense left right marker'.split(),
                      [U32,U32,C.POINTER(U16),U32,U32,U32,U64,I,I,U32,U32,U32]))
class New(C.Structure):
    _fields_=list(zip('team duelist code controller location sequence position'.split(),
                      [U8,U8,U32,U8,U32,U32,U32]))
Reader=C.CFUNCTYPE(None,P,U32,C.POINTER(Card))
Loader=C.CFUNCTYPE(I,P,P,S)
Logger=C.CFUNCTYPE(None,P,S,I)
class Options(C.Structure):
    _fields_=list(zip('seed flags team1 team2 reader p1 loader p2 log p3 done p4 unsafe'.split(),
                      [U64*4,U64,U32*3,U32*3,Reader,P,Loader,P,Logger,P,P,P,U8]))

def load(name):
    with gzip.open(ROOT/(name+'.json.gz')) as f:
        return json.load(f)

class Core:
    def __init__(self):
        lib=C.CDLL(LIB)
        def bind(name,result,*args):
            fn=getattr(lib,'OCG_'+name)
            fn.restype=result
            fn.argtypes=args
            setattr(self,name,fn)
        bind('GetVersion',None,C.POINTER(I),C.POINTER(I))
        a,b=I(),I()
        self.GetVersion(C.byref(a),C.byref(b))
        if (a.value,b.value)!=(11,0):
            raise RuntimeError('Need OCG API 11.0')
        bind('CreateDuel',I,C.POINTER(P),C.POINTER(Options))
        bind('DestroyDuel',None,P)
        bind('DuelNewCard',None,P,C.POINTER(New))
        bind('StartDuel',None,P)
        bind('DuelProcess',I,P)
        bind('DuelGetMessage',P,P,C.POINTER(U32))
        bind('DuelSetResponse',None,P,S,U32)
        bind('LoadScript',I,P,S,U32,S)
        bind('DuelQueryCount',U32,P,U8,U32)
        cards=load('cards')
        self.cards={}
        self.scripts={}
        self.errors=[]
        for code,(alias,sets,t,atk,df,lvl,race,attr,_) in cards.items():
            codes=[(sets>>n)&65535 for n in range(0,64,16) if (sets>>n)&65535]
            link=t&0x4000000
            self.cards[int(code)]=Card(int(code),alias,(U16*5)(*codes),t,lvl&255,attr,race,
                atk,0 if link else df,(lvl>>24)&255,(lvl>>16)&255,df if link else 0)
        @Reader
        def reader(_,code,out):
            if code in self.cards:
                C.memmove(out,C.byref(self.cards[code]),C.sizeof(Card))
            elif code:
                self.errors.append('unknown card '+str(code))
        @Loader
        def loader(_,ptr,name):
            if name not in self.scripts:
                file=Path(name.decode()).name
                for folder in ('','official','unofficial','pre-release','pre-errata'):
                    path=SCRIPTS/folder/file
                    if path.is_file():
                        self.scripts[name]=path.read_bytes()
                        break
                else:
                    return 0
            buf=self.scripts[name]
            return self.LoadScript(ptr,buf,len(buf),name)
        @Logger
        def log(_,msg,kind):
            if kind==0:
                self.errors.append(msg.decode(errors='replace')[:200])
        self.reader,self.loader,self.log=reader,loader,log

    def start(self,seed,pair,lp):
        self.errors.clear()
        rng=random.Random(seed)
        team=(U32*3)(lp,5,1)
        opts=Options((U64*4)(*[rng.getrandbits(64) for _ in range(4)]),
                     0x2e800,team,team,self.reader,None,self.loader,None,self.log)
        ptr=P()
        if self.CreateDuel(C.byref(ptr),C.byref(opts)):
            raise RuntimeError('Cannot create duel')
        self.ptr=ptr
        for name in (b'constant.lua',b'utility.lua'):
            if not self.loader(None,ptr,name):
                raise RuntimeError((name,self.errors))
        for seat,(main,extra) in enumerate(pair):
            main=list(main)
            rng.shuffle(main)
            for loc,zone in [(1,main),(64,extra)]:
                for code in zone:
                    card=self.cards[code]
                    if card.type&32 and not any((SCRIPTS/f/f'c{code}.lua').is_file()
                                              for f in ('official','unofficial','pre-release','pre-errata')):
                        self.errors.append('missing script '+str(code))
                    self.DuelNewCard(ptr,C.byref(New(seat,0,code,seat,loc,0,8)))
        self.StartDuel(ptr)

    def messages(self):
        size=U32()
        ptr=self.DuelGetMessage(self.ptr,C.byref(size))
        data=C.string_at(ptr,size.value)
        i=0
        while i<len(data):
            length=struct.unpack_from('<I',data,i)[0]
            i+=4
            yield data[i:i+length]
            i+=length

    def respond(self,answer):
        if isinstance(answer,int):
            answer=struct.pack('<i',answer)
        self.DuelSetResponse(self.ptr,answer,len(answer))
