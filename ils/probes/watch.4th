\ ils/probes/watch.4th - sync-lag Prometheus textfile probe (Phase 1).
\ Invoked by /usr/local/sbin/ils-watch.sh (/etc/cron.d/ils-probes, every
\ minute, staged by ils-infra 70-monitoring.sh):
\   pforth_standalone -q watch.4th < /dev/null > ils_watch.prom.tmp
\ stdout IS the metric file: every line printed here gets scraped. The
\ wrapper appends the meshgraph_sync_probe_ts freshness line (it has a
\ clock; the read-only probe ABI deliberately does not) and renames the
\ file atomically.
\
\ Exit-code contract (found live in the pForth slice, Nov 29 2026): this
\ file NEVER ends with BYE - a BYE from inside a source file unwinds
\ through the include machinery and the exit code becomes 0, masking
\ the verdict. The clean EOF exit is what returns BYE-CODE; the fail
\ path stores -1 (exit 255). stdin < /dev/null forces the EOF exit.
\
\ Semantics mirror ils/sync/daemon.py EXACTLY:
\   head       ^zchgSeq            (undefined = 0, as the daemon reads)
\   checkpoint ^syncState("mesh")  (undefined = 0)
\   lag        head - checkpoint   (THE pipeline-death metric)
\ A fresh empty pipeline is therefore all-zero gauges, NOT a failure -
\ it is what the daemon's own idle logs report. Failure contract: a real
\ read error prints exactly one line, meshgraph_sync_probe_success 0,
\ and nothing else; a probe that cannot even run leaves an absent/empty
\ file. Alert pair: probe_success 0 (probe broken) and time() minus
\ probe_ts (ProbeStale, cron dead).
\
\ Read-only ABI (ils/probes/pforth_custom.c, frozen at build time):
\ YDB.GET returns GVUNDEF (-150372994) for an undefined node, never an
\ empty value; values are plain ASCII integers (the daemon writes
\ str(seq), the trigger writes $INCREMENT). Any other negative status
\ is a real error: fail closed, never guess.

-150372994 constant YDB.GVUNDEF

variable ilsn          \ ilstoint accumulator
variable ilshead
variable ilsckpt
variable ilsok         \ cleared on the first real read error

\ ilstoint ( addr len -- n ) ASCII decimal; empty string -> 0
: ilstoint ( addr len -- n )
    0 ilsn !
    0                 \ ( addr len 0 ): ?DO consumes ( limit start )
    ?DO               \ ( addr )
        i over + c@ 48 -    \ ( addr digit )
        ilsn @ 10 * +       \ ( addr acc*10+digit )
        ilsn !              \ ( addr )
    LOOP
    drop
    ilsn @
;

\ ilfail ( -- ) print the fail verdict once and set the exit code
: ilfail
    ." meshgraph_sync_probe_success 0" CR
    -1 BYE-CODE !
;

\ ilnum ( n -- ) signed decimal WITHOUT a trailing space. The Forth
\ `.` prints "n " (number + space), and the Prometheus text format
\ reads the empty third token as a timestamp, fails to parse, and
\ node_exporter drops the WHOLE ils_watch.prom file - found live Dec 2
\ 2026 (the phase-1 sync panels had been blind since the Nov 29 watch
\ slice; only the wrapper's printf lines survived). Standard pictured
\ output: <# #s #> with SIGN for negatives.
: ilnum ( n -- )
    dup >r abs 0 <# #s r> sign #> type
;

\ ilread ( nameA nameL subA subL -- n ) GET with daemon semantics:
\   status 0 -> parsed value; GVUNDEF -> 0 (undefined, like the daemon);
\   any other negative -> real error: verdict line, clear ilsok, yield 0
: ilread ( na nl sa sl -- n )
    YDB.GET
    dup 0= IF
        drop YDB.BUF YDB.BUFLEN ilstoint
        EXIT
    THEN
    dup YDB.GVUNDEF = IF
        drop 0
        EXIT
    THEN
    drop
    ilsok @ IF
        ilfail
        0 ilsok !
    THEN
    0
;

: watch
    1 ilsok !
    s" ^zchgSeq" 0 0 ilread ilshead !
    s" ^syncState" s" mesh" ilread ilsckpt !
    ilsok @ IF
        ." # HELP meshgraph_sync_lag Change-log records appended but not yet projected." CR
        ." # TYPE meshgraph_sync_lag gauge" CR
        ." meshgraph_sync_lag " ilshead @ ilsckpt @ - ilnum CR
        ." # HELP meshgraph_sync_head Highest allocated change-log sequence." CR
        ." # TYPE meshgraph_sync_head gauge" CR
        ." meshgraph_sync_head " ilshead @ ilnum CR
        ." # HELP meshgraph_sync_checkpoint Last durably projected change-log sequence." CR
        ." # TYPE meshgraph_sync_checkpoint gauge" CR
        ." meshgraph_sync_checkpoint " ilsckpt @ ilnum CR
        ." # HELP meshgraph_sync_probe_success 1 when every probe read was clean." CR
        ." # TYPE meshgraph_sync_probe_success gauge" CR
        ." meshgraph_sync_probe_success 1" CR
    THEN
;

watch
