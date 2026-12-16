"""Sample outputs of Xen tools for tests."""

XL_INFO_DOM0_SAMPLE = """\
host                   : xen-host
release                : 7.1.0-default+
version                : #1668 SMP PREEMPT_DYNAMIC Thu Jun 25 09:49:21 CEST 2026
machine                : x86_64
nr_cpus                : 8
max_cpu_id             : 7
nr_nodes               : 1
cores_per_socket       : 4
threads_per_core       : 2
cpu_mhz                : 3392.148
hw_caps                : bfebfbff:77fafbff:2c100800:00000021:00000001:000027ab:00000000:00000100
virt_caps              : pv hvm hvm_directio pv_directio hap shadow gnttab-v1 gnttab-v2
total_memory           : 16292
free_memory            : 14043
sharing_freed_memory   : 0
sharing_used_memory    : 0
outstanding_claims     : 0
free_cpus              : 0
xen_major              : 4
xen_minor              : 23
xen_extra              : -unstable
xen_version            : 4.23-unstable
xen_caps               : xen-3.0-x86_64 hvm-3.0-x86_32 hvm-3.0-x86_32p hvm-3.0-x86_64
xen_scheduler          : credit2
xen_pagesize           : 4096
platform_params        : virt_start=0x0
xen_changeset          : Wed Feb 25 12:16:53 2026 +0000 git:e6b68789d4-dirty
xen_commandline        : dom0_mem=2G loglvl=all guest_loglvl=all com1=57600,8n1 console=com1,vga sync_console
cc_compiler            : gcc (SUSE Linux) 11.3.0
cc_compile_by          : root
cc_compile_domain      : example.org
cc_compile_date        : Wed Jul  1 13:03:52 CEST 2026
build_id               : 0000000000000000000000000000000000000000
xend_config_format     : 4
"""
