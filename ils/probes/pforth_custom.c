/* pforth_custom.c - ILS read-only YottaDB probe words for pForth.
**
** This file REPLACES csrc/pfcustom.c in the pinned pForth tree at build
** time (ils/probes/build_pforth.sh does the copy). pfcustom.c is the
** documented pForth extension point: the kernel calls
** LoadCustomFunctionTable()/CompileCustomFunctions() at boot, so the
** words below exist in both the dev pforth and pforth_standalone. The
** default upstream file carries only CTest0/CTest1 samples.
**
** READ-ONLY BY CONSTRUCTION (design doc "Monitoring via Forth",
** decision 2026-11-23): the only YottaDB entry points referenced
** anywhere in this file are ydb_get_s, ydb_data_s, ydb_subscript_next_s,
** ydb_subscript_previous_s and ydb_node_next_s. There is NO binding for
** ydb_set_s, ydb_delete_s, ydb_incr_s, ydb_lock_s or any other mutating
** call - a probe that cannot write is physics, not discipline. If a
** future word needs to mutate, it does not belong in this file.
**
** ABI (cell_t = 64-bit on x86_64; Forth strings are addr/len pairs,
** NOT NUL-terminated; subLen 0 means "no subscript"):
**
**   YDB.GET        ( nameAddr nameLen subAddr subLen -- status )
**       Value of ^name[sub] into the result buffer. status 0 = ok, read
**       the value via YDB.BUF/YDB.BUFLEN; negative = YottaDB error.
**       An undefined node is NOT an empty value: GET returns GVUNDEF
**       (global) / LVUNDEF (local). Probe with DATA first, or expect
**       those codes. (Verified against real r2.04, sandbox Nov 29.)
**   YDB.DATA       ( nameAddr nameLen subAddr subLen -- datacode|status )
**       ydb_data_s: 0 undef, 1 value-no-descendants, 10 no-value-desc,
**       11 value+desc; negative on error. datacodes are >= 0 so the two
**       return kinds cannot collide. DATA is the healthy-node probe:
**       status is always 0 on a healthy region, even for undefined
**       nodes.
**   YDB.NEXT       ( nameAddr nameLen subAddr subLen -- status )
**       $ORDER forward. status 0 = next subscript found (BUFLEN > 0);
**       NODEEND (-151027922) = end of walk (BUFLEN 0) - NOT an error,
**       it is the healthy empty-region result; other negative = error.
**       subLen 0 = the $O(^name("")) form (one empty starting
**       subscript). A bare zero-subscript call is NOT a walk start:
**       it returns NODEEND immediately, even when data exists, so
**       probes must pass subLen 0 (empty-sub form) to start a walk.
**       (Verified: 0-sub vs empty-sub vs data-present, sandbox Nov 29.)
**   YDB.PREV       ( nameAddr nameLen subAddr subLen -- status )
**       $ORDER backward, same conventions (NODEEND at walk start).
**   YDB.NODE.NEXT  ( nameAddr nameLen subAddr subLen -- status )
**       $QUERY forward: the first subscript of the next existing node
**       into the result buffer (BUFLEN 0 = end). Deeper subscripts
**       land in scratch buffers, not the result area. CAVEAT found
**       live in sandbox (Nov 29): ret_subs_used is input AND output -
**       on input it is the ret_subsarray DIMENSION, and the engine
**       fails with INSUFFSUBS as soon as the next node has more
**       subscripts than that value; this wrapper pre-sets it to
**       YDB_MAX_SUBS. status 0 = node found; NODEEND = end of walk.
**   YDB.BUF        ( -- addr )   result buffer address
**   YDB.BUFLEN     ( -- len )    result bytes used by the last call
**
** The result area is one static 1 MiB (YDB_MAX_STR) buffer: the words
** are NOT reentrant; probes are sequential by design. The environment
** (ydb_dist, ydb_gbldir) is the caller's responsibility - probe words
** never set or modify it.
**
** pForth license applies to this derived file (0BSD), consistent with
** the upstream tree it replaces a file in.
*/

#include "pf_all.h"
#include "libyottadb.h"

#define ILS_RESULT_SIZE   YDB_MAX_STR          /* 1 MiB string ceiling */
#define ILS_DEEP_SUB_SIZE 256                  /* scratch for $QUERY levels 2..N */

static char   ils_result_buf[ILS_RESULT_SIZE];
static cell_t ils_result_len = 0;
static char   ils_deep_subs[YDB_MAX_SUBS][ILS_DEEP_SUB_SIZE];

static cell_t IlsGet( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen );
static cell_t IlsData( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen );
static cell_t IlsSubNext( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen );
static cell_t IlsSubPrev( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen );
static cell_t IlsNodeNext( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen );
static cell_t IlsBuf( void );
static cell_t IlsBufLen( void );

/* Mark an OUTPUT buffer: capacity len_alloc, nothing used yet. */
static void ils_mkbuf( ydb_buffer_t *b, char *addr, int capacity )
{
    b->buf_addr = addr;
    b->len_alloc = (unsigned int) capacity;
    b->len_used = 0;
}

/* name + optional single subscript. Forth strings are addr/len pairs;
 * subLen 0 means no subscript (^name rather than ^name(sub)). */
static void ils_setup( ydb_buffer_t *varname, cell_t NameAddr, cell_t NameLen,
                       ydb_buffer_t *sub, cell_t SubAddr, cell_t SubLen,
                       int *subs_used )
{
    varname->buf_addr = (char *) NameAddr;
    varname->len_alloc = (unsigned int) NameLen;
    varname->len_used = (unsigned int) NameLen;

    if( SubLen > 0 )
    {
        sub[0].buf_addr = (char *) SubAddr;
        sub[0].len_alloc = (unsigned int) SubLen;
        sub[0].len_used = (unsigned int) SubLen;
        *subs_used = 1;
    }
    else
    {
        *subs_used = 0;
    }
}

static cell_t IlsGet( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen )
{
    ydb_buffer_t varname, sub[1], ret;
    int subs_used;
    int status;

    ils_setup( &varname, NameAddr, NameLen, sub, SubAddr, SubLen, &subs_used );
    ils_mkbuf( &ret, ils_result_buf, ILS_RESULT_SIZE );

    status = ydb_get_s( &varname, subs_used, sub, &ret );
    ils_result_len = (YDB_OK == status) ? (cell_t) ret.len_used : 0;
    return (cell_t) status;
}

static cell_t IlsData( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen )
{
    ydb_buffer_t varname, sub[1];
    unsigned int data = YDB_DATA_ERROR;
    int subs_used;
    int status;

    ils_setup( &varname, NameAddr, NameLen, sub, SubAddr, SubLen, &subs_used );

    status = ydb_data_s( &varname, subs_used, sub, &data );
    if( YDB_OK != status ) return (cell_t) status;
    return (cell_t) data;         /* 0/1/10/11, all >= 0 */
}

/* Like ils_setup, but for the $ORDER walk words: subLen 0 becomes ONE
 * EMPTY subscript, the M form $O(^name("")) - the only form that walks
 * level 1. A bare 0-subscript call is not an error but is not a walk
 * start either: it returns NODEEND immediately even when data exists
 * (verified with live data, sandbox Nov 29 2026).
 * $QUERY (YDB.NODE.NEXT) keeps subs_used 0 = $Q(^name), which IS legal. */
static char ils_empty_sub[1];

static void ils_setup_order( ydb_buffer_t *varname, cell_t NameAddr, cell_t NameLen,
                             ydb_buffer_t *sub, cell_t SubAddr, cell_t SubLen,
                             int *subs_used )
{
    varname->buf_addr = (char *) NameAddr;
    varname->len_alloc = (unsigned int) NameLen;
    varname->len_used = (unsigned int) NameLen;

    if( SubLen > 0 )
    {
        sub[0].buf_addr = (char *) SubAddr;
        sub[0].len_alloc = (unsigned int) SubLen;
        sub[0].len_used = (unsigned int) SubLen;
    }
    else
    {
        sub[0].buf_addr = ils_empty_sub;
        sub[0].len_alloc = 1;
        sub[0].len_used = 0;
    }
    *subs_used = 1;
}

static cell_t IlsSubNext( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen )
{
    ydb_buffer_t varname, sub[1], ret;
    int subs_used;
    int status;

    ils_setup_order( &varname, NameAddr, NameLen, sub, SubAddr, SubLen, &subs_used );
    ils_mkbuf( &ret, ils_result_buf, ILS_RESULT_SIZE );

    status = ydb_subscript_next_s( &varname, subs_used, sub, &ret );
    ils_result_len = (YDB_OK == status) ? (cell_t) ret.len_used : 0;
    return (cell_t) status;
}

static cell_t IlsSubPrev( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen )
{
    ydb_buffer_t varname, sub[1], ret;
    int subs_used;
    int status;

    ils_setup_order( &varname, NameAddr, NameLen, sub, SubAddr, SubLen, &subs_used );
    ils_mkbuf( &ret, ils_result_buf, ILS_RESULT_SIZE );

    status = ydb_subscript_previous_s( &varname, subs_used, sub, &ret );
    ils_result_len = (YDB_OK == status) ? (cell_t) ret.len_used : 0;
    return (cell_t) status;
}

static cell_t IlsNodeNext( cell_t NameAddr, cell_t NameLen, cell_t SubAddr, cell_t SubLen )
{
    ydb_buffer_t varname, sub[1], retsubs[YDB_MAX_SUBS];
    /* INPUT as well as output: the engine reads ret_subs_used as the
     * ret_subsarray dimension on entry (INSUFFSUBS if the next node
     * needs more subscripts than that; found live with data present,
     * sandbox Nov 29 2026) and overwrites it with the actual count. */
    int ret_subs_used = YDB_MAX_SUBS;
    int subs_used;
    int i;
    int status;

    ils_setup( &varname, NameAddr, NameLen, sub, SubAddr, SubLen, &subs_used );
    /* Level 1 lands in the shared result buffer; deeper levels in scratch
     * (probes walk single-level trees; documented limitation). */
    ils_mkbuf( &retsubs[0], ils_result_buf, ILS_RESULT_SIZE );
    for( i = 1; i < YDB_MAX_SUBS; i++ )
        ils_mkbuf( &retsubs[i], ils_deep_subs[i], ILS_DEEP_SUB_SIZE );

    status = ydb_node_next_s( &varname, subs_used, sub, &ret_subs_used, retsubs );
    if( (YDB_OK == status) && (ret_subs_used >= 1) )
        ils_result_len = (cell_t) retsubs[0].len_used;
    else
        ils_result_len = 0;
    return (cell_t) status;
}

static cell_t IlsBuf( void )
{
    return (cell_t)(intptr_t) ils_result_buf;
}

static cell_t IlsBufLen( void )
{
    return ils_result_len;
}

/****************************************************************
** CustomFunctionTable - do not change the name; the pForth kernel
** uses it. Order MUST match CompileCustomFunctions() below.
****************************************************************/

#ifdef PF_NO_GLOBAL_INIT
#define NUM_CUSTOM_FUNCTIONS  (7)
CFunc0 CustomFunctionTable[NUM_CUSTOM_FUNCTIONS];

Err LoadCustomFunctionTable( void )
{
    CustomFunctionTable[0] = IlsGet;
    CustomFunctionTable[1] = IlsData;
    CustomFunctionTable[2] = IlsSubNext;
    CustomFunctionTable[3] = IlsSubPrev;
    CustomFunctionTable[4] = IlsNodeNext;
    CustomFunctionTable[5] = IlsBuf;
    CustomFunctionTable[6] = IlsBufLen;
    return 0;
}
#else
CFunc0 CustomFunctionTable[] =
{
    (CFunc0) IlsGet,
    (CFunc0) IlsData,
    (CFunc0) IlsSubNext,
    (CFunc0) IlsSubPrev,
    (CFunc0) IlsNodeNext,
    (CFunc0) IlsBuf,
    (CFunc0) IlsBufLen
};
#endif

/****************************************************************
** CompileCustomFunctions - do not change the name; the pForth
** kernel calls it at boot to add the words to the dictionary.
****************************************************************/

#if (!defined(PF_NO_INIT)) && (!defined(PF_NO_SHELL))
Err CompileCustomFunctions( void )
{
    Err err;
    int i = 0;

    err = CreateGlueToC( "YDB.GET",        i++, C_RETURNS_VALUE, 4 ); if( err < 0 ) return err;
    err = CreateGlueToC( "YDB.DATA",       i++, C_RETURNS_VALUE, 4 ); if( err < 0 ) return err;
    err = CreateGlueToC( "YDB.NEXT",       i++, C_RETURNS_VALUE, 4 ); if( err < 0 ) return err;
    err = CreateGlueToC( "YDB.PREV",       i++, C_RETURNS_VALUE, 4 ); if( err < 0 ) return err;
    err = CreateGlueToC( "YDB.NODE.NEXT",  i++, C_RETURNS_VALUE, 4 ); if( err < 0 ) return err;
    err = CreateGlueToC( "YDB.BUF",        i++, C_RETURNS_VALUE, 0 ); if( err < 0 ) return err;
    err = CreateGlueToC( "YDB.BUFLEN",     i++, C_RETURNS_VALUE, 0 ); if( err < 0 ) return err;

    return 0;
}
#else
Err CompileCustomFunctions( void ) { return 0; }
#endif
