import struct,sys
src,out=sys.argv[1],sys.argv[2]
d=open(src,'rb').read()
segs=[]
for i in range(0x20,0x160,20):
    off,load,size,_,_=struct.unpack_from('>5I',d,i)
    if size in(0,0xffffffff) or off>len(d): break
    if load>=0x10000000: segs.append((off,load,size))
base=min(l for o,l,s in segs); end=max(l+s for o,l,s in segs)
img=bytearray(end-base)
for o,l,s in segs: img[l-base:l-base+s]=d[0x200+o:0x200+o+s]
open(out,'wb').write(img); open(out.rsplit('.',1)[0]+'.base','w').write(hex(base))
print(out,hex(base),hex(end),len(segs),'segments')
