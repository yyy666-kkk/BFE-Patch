# Hooks entered by JMP on the original E4190 frame (aligned, with home space).
.intel_syntax noprefix
.text
base:
.macro at rva
.org \rva - 0xe0000
.endm
.macro addr name, rva
.set \name, base + \rva - 0xe0000
.endm
.macro hook name, site, target, n
at \site
\name:
jmp \target
.fill \n-5,1,0x90
\name\()_end:
.endm
addr read_flags,0x40c50
addr read_owner,0x40dd0
addr read_progress,0x40e50
addr log_line,0xc57e0
addr goals,0x3145a0
addr n_goals,0x7f3898
addr mode,0x7edff8
addr attack,0xe4b95
addr no_assignment,0xe4ba7
addr index_resume,0xe4be4
addr stock_hold,0xe4c29
addr stock_replan,0xe4c61
addr special_hold,0xe4c9e
addr sample_resume,0xe8b22
addr sample_progress,0xe8b3a
addr sample_reset,0xe8b44

hook assignment_hook,0xe4b8e,assignment,7
hook index_hook,0xe4bde,index_check,6
hook objective_hook,0xe4c23,objective,6
hook sample_hook,0xe8b16,sample,12
hook progress_hook,0xe8b34,progress,6

at 0x227bf0
front:
assignment:
    cmp dword ptr [rip+mode],2
    jne assignment_keep
    cmp byte ptr [rsp+0x70],0
    jne assignment_keep
    mov dword ptr [rsp+0x20],0
    imul rax,r12,56
    lea rdx,[rip+goals]
    mov rax,[rdx+rax]
    jmp check_current
assignment_keep:
    mov [rsp+0x78],ebx
    cmp [rdi+0x28],ebx
    jmp attack

index_check:
    movsxd rax,dword ptr [rdi+0x28]
    test eax,eax
    js index_resume
    cmp eax,[rip+n_goals]
    jae stock_replan
    test eax,eax
    jmp index_resume

objective:
    cmp byte ptr [rbp-0x7c],r13b
    jne special_hold
    cmp dword ptr [rip+mode],2
    jne stock_hold
    cmp byte ptr [rsp+0x70],0
    jne stock_hold
    mov dword ptr [rsp+0x20],1
    mov rax,rbx

# +20/+28/+30/+38 are dead outgoing stack arguments at these two sites.
check_current:
    mov [rsp+0x28],rax
    lea rcx,[rax+0x180]
    call read_owner
    cmp eax,[rbp-0x28]
    jne retain
    mov rax,[rsp+0x28]
    lea rcx,[rax+0x2ec]
    call read_progress
    comiss xmm0,xmm11
    jb retain
    mov dword ptr [rsp+0x30],0
candidate:
    mov eax,[rsp+0x30]
    cmp eax,64
    jae retain
    cmp eax,[rip+n_goals]
    jae retain
    imul rax,rax,56
    lea rdx,[rip+goals]
    cmp byte ptr [rdx+rax+0x34],0
    je next
    mov rax,[rdx+rax]
    test rax,rax
    jz next
    cmp rax,[rsp+0x28]
    je next
    mov [rsp+0x38],rax
    lea rcx,[rax+0x2fc]
    call read_flags
    and al,0x12
    cmp al,0x12
    jne next
    mov rax,[rsp+0x38]
    lea rcx,[rax+0x180]
    call read_owner
    cmp eax,[rbp-0x28]
    jne release
    mov rax,[rsp+0x38]
    lea rcx,[rax+0x2ec]
    call read_progress
    comiss xmm0,xmm11
    jp next
    jb release
next:
    inc dword ptr [rsp+0x30]
    jmp candidate
retain:
    cmp dword ptr [rsp+0x20],0
    je assignment_keep
    jmp stock_hold
release:
    cmp dword ptr [rsp+0x20],0
    je no_assignment
    mov r8d,[rdi+0x28]
    cmp r12d,r8d
    jne report
    mov r12d,-1
    mov [rsp+0x78],r12d
report:
    mov edx,r15d
    lea rcx,[rip+front_fmt]
    call log_line
    jmp stock_replan
front_end:
front_fmt:
    .asciz "frontline_task_invalidated index=%u goal=%d reason=friendly_complete"
front_fmt_end:

sample:
    movss xmm3,[rip+sample_seconds]
    comiss xmm3,xmm2
    movss [rdi+0x100c],xmm2
    jmp sample_resume
progress:
    movss xmm3,[rip+min_progress]
    comiss xmm3,xmm0
    jbe sample_reset
    jmp sample_progress
recovery_end:
.align 16,0
angles:
    .float 1.5707963,-1.5707963,2.3561945,-2.3561945
    .float 0.78539816,-0.78539816,3.1415927,0
sample_seconds: .float 0.65
min_progress: .float 0.25
total_seconds: .float 1.80
recovery_data_end:
