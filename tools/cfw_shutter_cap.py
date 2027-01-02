#!/usr/bin/env python3
"""Min. Shutter 1/250 at the widest apertures.

The stock exposure program caps Tv per aperture: 112 = 1/128 s at the three widest (table 0x201ce7da). With
Min. Shutter = 1/250 (Tv 127) the firmware raises the gain for 1/250, then its last step clamps Tv back to the cap: too
bright by up to 9/16 EV. So every read of that table gives max(cap, chosen limit). Auto, junk and 1/30..1/125 are below
112, so nothing changes there. The lens allows 154 = 1/790 s at those apertures (the firmware's own table 12 entries
further on).

Hook sites (stock code -> bl):
  capmax   where the cap is stored, `seth r0,#hi`: r1 = cap, r0 rebuilt here, lr saved by the caller
  capstep  brightness step, `ldub r0,@r0 -> add r2,r10`: r0 = cap, r1 dead, lr saved; stop down only past the cap"""

STEP_OLD = '209002aa'                                  # ldub r0,@r0 -> add r2,r10

def src(sp, set_off, nopts, tvtab, hi):
    """tvtab: address (or label) of nopts bytes, Tv per setting, 0 for Auto; hi: upper half the capmax site loads in r0.
    capmax is last: audit_refs reads code in a line and would carry its r0 into a routine placed after it"""
    return f'''
    capstep:
        push lr
        ldub r0,@r0
        add r2,r10
        bl cap
        pop lr
        jmp lr
    cap:                                    ; r0 = max(r0, chosen limit); clobbers r1
        push r2
        li32 r1,#{sp:#x}
        ld r1,@r1
        ldub r1,@({set_off},r1)
        cmpui r1,#{nopts}
        bnc cp1
        li32 r2,#{tvtab}
        add r1,r2
        ldub r1,@r1
        cmpu r0,r1
        bnc cp1
        mv r0,r1
    cp1:
        pop r2
        jmp lr
    capmax:
        push lr
        mv r0,r1
        bl cap
        mv r1,r0
        seth r0,#{hi:#x}
        pop lr
        jmp lr
    '''
