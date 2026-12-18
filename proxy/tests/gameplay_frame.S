/* Win64 harness for entering an installed hook or stock block mid-function.
   Test globals supply the game register/frame values. Outbound jumps capture
   the branch result and restore the C caller's original nonvolatiles. */
.intel_syntax noprefix
.text
.global run_game_frame, frame_yes, frame_no
run_game_frame:
    .irp reg,rbp,rbx,rsi,rdi,r12,r13,r14,r15
        push \reg
    .endr
    sub rsp,0x168
    .set i,0
    .irp reg,xmm6,xmm7,xmm8,xmm9,xmm10,xmm11,xmm12,xmm13,xmm14,xmm15
        movaps [rsp+0xc0+i*16],\reg
        .set i,i+1
    .endr
    mov rax,[rip+frame_roster]
    mov [rsp+0x38],rax
    mov rax,[rip+frame_manager]
    mov [rsp+0x40],rax
    .set i,0
    .irp reg,rax,rcx,rdx,r8,r9,r10,r11,rsi,rdi,rbp,r12,r13,r14,r15,rbx
        mov \reg,[rip+frame_gpr+i*8]
        .set i,i+1
    .endr
    .set i,0
    .irp reg,xmm0,xmm1,xmm2,xmm3,xmm4,xmm5,xmm6,xmm7,xmm8,xmm9,xmm10,xmm11,xmm12,xmm13,xmm14,xmm15
        movss \reg,[rip+frame_xmm+i*4]
        .set i,i+1
    .endr
    jmp [rip+frame_entry]

frame_yes:
    mov byte ptr [rip+frame_branch],1
    jmp capture
frame_no:
    mov byte ptr [rip+frame_branch],0
capture:
    .set i,0
    .irp reg,rax,rcx,rdx,r8,r9,r10,r11,rsi,rdi,rbp,r12,r13,r14,r15,rbx
        mov [rip+frame_gpr+i*8],\reg
        .set i,i+1
    .endr
    .set i,0
    .irp reg,xmm0,xmm1,xmm2,xmm3,xmm4,xmm5,xmm6,xmm7,xmm8,xmm9,xmm10,xmm11,xmm12,xmm13,xmm14,xmm15
        movss [rip+frame_xmm+i*4],\reg
        .set i,i+1
    .endr
    .set i,0
    .irp reg,xmm6,xmm7,xmm8,xmm9,xmm10,xmm11,xmm12,xmm13,xmm14,xmm15
        movaps \reg,[rsp+0xc0+i*16]
        .set i,i+1
    .endr
    add rsp,0x168
    .irp reg,r15,r14,r13,r12,rdi,rsi,rbx,rbp
        pop \reg
    .endr
    ret
