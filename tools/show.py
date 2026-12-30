import re,pickle,sys
import os; m=os.environ.get('CAM','gx200'); b=open(f'dis/{m}.bin','rb').read(); base,refs,calls=pickle.load(open(f'dis/{m}.pkl','rb'))
L=[]
for l in open(f'dis/{m}.s'):
    p=l.rstrip('\n').split('\t')
    if len(p)>=3:
        try:L.append((int(p[0].strip().rstrip(':'),16),' '.join(p[2:])))
        except:pass
# function starts = seth/or3/jl targets w/ push lr nearby, simple: after jmp lr
def show(lo,hi,only=None):
    reg={}
    for a,t in L:
        if lo<=a<hi:
            note=''
            x=re.search(r'seth (\w+),#(0x[0-9a-f]+)',t)
            if x: reg[x[1]]=int(x[2],16)<<16
            x=re.search(r'or3 (\w+),(\w+),#(0x[0-9a-f]+)',t)
            if x and x[2] in reg: v=reg[x[2]]|int(x[3],16); note=hex(v); reg[x[1]]=v
            x=re.search(r'@\((-?(?:0x[0-9a-f]+|\d+)),(\w+)\)',t)
            if x and x[2] in reg: note=hex((reg[x[2]]+int(x[1],0))&0xffffffff)
            print(f'{a:08x} {t:46s}{note}')
if __name__=='__main__':
    for r in sys.argv[1:]:
        lo,hi=[int(x,16) for x in r.split('-')]; print('-----',r); show(lo,hi)
