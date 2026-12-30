import sys,re,struct,collections,pickle
m=sys.argv[1]; b=open(f'dis/{m}.bin','rb').read(); base=int(open(f'dis/{m}.base').read(),16)
# parse disassembly
ins=[]
for l in open(f'dis/{m}.s'):
    p=l.rstrip('\n').split('\t')
    if len(p)<3: continue
    try: a=int(p[0].strip().rstrip(':'),16)
    except: continue
    ins.append((a,'\t'.join(p[2:])))
# address loads: seth rX,#0xhhhh ... or3/add3 rX,rX / ld rd,@(disp,rX)
refs=collections.defaultdict(list); reg={}
calls=collections.defaultdict(list); entry=set()
for a,t in ins:
    for part in t.split('||'):
        part=part.strip().replace('\t',' ')
        x=re.match(r'seth (\w+),#(0x[0-9a-f]+|\d+)',part)
        if x: reg[x[1]]=(int(x[2],0)<<16,a); continue
        x=re.match(r'or3 (\w+),(\w+),#(0x[0-9a-f]+|\d+)',part)
        if x and x[2] in reg and a-reg[x[2]][1]<80: refs[reg[x[2]][0]|int(x[3],0)].append(a)
        x=re.match(r'add3 (\w+),(\w+),#?(-?(?:0x[0-9a-f]+|\d+))',part)
        if x and x[2] in reg and a-reg[x[2]][1]<80: refs[(reg[x[2]][0]+int(x[3],0))&0xffffffff].append(a)
        x=re.match(r'(ld|st|ldh|lduh|sth|ldb|ldub|stb) .*@\((-?(?:0x[0-9a-f]+|\d+)),(\w+)\)',part)
        if x and x[3] in reg and a-reg[x[3]][1]<80: refs[(reg[x[3]][0]+int(x[2],0))&0xffffffff].append(a)
        x=re.match(r'bl(?:\.\w)? ([0-9a-f]+|0x[0-9a-f]+)\b',part)
        if x: t2=int(x[1],16); calls[t2].append(a)
        x=re.match(r'ld24 (\w+),#?([0-9a-fx]+)',part)
pickle.dump((base,dict(refs),dict(calls)),open(f'dis/{m}.pkl','wb'))
print(m,'ins',len(ins),'refs',len(refs),'call targets',len(calls))
