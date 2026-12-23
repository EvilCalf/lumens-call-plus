"""Decode API 11 MSG_SELECT_SUM, returning only optional card indices."""
import struct

def choose_sum(msg):
    mode,target,minimum,maximum=struct.unpack_from('<BIII',msg,2)
    def group(pos):
        count,=struct.unpack_from('<I',msg,pos)
        pos+=4
        values=[]
        for _ in range(count):
            a,b=struct.unpack_from('<HH',msg,pos+14)
            values.append((a,b) if b else (a,))
            pos+=18
        return values,pos

    mandatory,pos=group(15)
    options,end=group(pos)
    if end!=len(msg):
        raise ValueError('select_sum layout')
    if mode:
        # The core requires max sum >= target, and dropping the smallest
        # contribution from the minimum sum must leave it below target.
        chosen=[]
        total=sum(max(v) for v in mandatory)
        for i,v in sorted(enumerate(options),key=lambda item:-max(item[1])):
            if total>=target:
                break
            chosen.append(i)
            total+=max(v)
        selected=mandatory+[options[i] for i in chosen]
        lows=[min(v) for v in selected]
        if total<target or (lows and sum(lows)-min(lows)>=target):
            # Mandatory cards can be smaller than the last optional card.
            # Search alternate subsets with the same lower-bound constraints.
            states={(0,0,65536):()}
            for j,values in enumerate(mandatory+options):
                nxt={} if j<len(mandatory) else dict(states)
                for (lo,hi,small),indices in states.items():
                    key=(lo+min(values),min(target,hi+max(values)),min(small,min(values)))
                    if key[0]-key[2]<target:
                        nxt[key]=indices if j<len(mandatory) else indices+(j-len(mandatory),)
                states=nxt
            chosen=next((idx for (_,hi,_),idx in states.items() if hi==target),None)
    else:
        states={(0,0):()}
        for j,values in enumerate(mandatory+options):
            required=j<len(mandatory)
            nxt={} if required else dict(states)
            for (total,count),indices in states.items():
                if not required and count>=maximum:
                    continue
                for value in values:
                    if total+value<=target:
                        nxt[total+value,count+int(not required)]=indices if required else indices+(j-len(mandatory),)
            states=nxt
        chosen=next((idx for (total,count),idx in states.items()
                     if total==target and minimum<=count<=maximum),None)
    if chosen is None:
        raise ValueError('No valid sum selection')
    return struct.pack('<II',0,len(chosen))+b''.join(struct.pack('<I',i) for i in chosen)
