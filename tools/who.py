import re,sys
exec(open(__import__('os').path.join(__import__('os').path.dirname(__file__),'show.py')).read().split("if __name__")[0])
want=[int(x,16) for x in sys.argv[1:]]
# any ref: seth/or3 pairs, bl/bra, and 32-bit data + 16-bit switch offsets
for w in want:
    r=[hex(x) for x in refs.get(w,[])]
    br=[hex(a) for a,t in L if re.search(r'(bl|bra|b\w+) .*0x%x\b'%w,t)]
    d=[]; i=-1; pb=w.to_bytes(4,'big')
    while (i:=b.find(pb,i+1))>=0: d.append(hex(base+i))
    print(hex(w),'refs',r,'branches',br[:5],'data',d[:6])
