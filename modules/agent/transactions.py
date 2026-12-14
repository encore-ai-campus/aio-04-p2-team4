"""Borrow the authorized home transaction without widening domain DB privileges."""
from contextlib import contextmanager
from psycopg.rows import dict_row
from psycopg.pq import TransactionStatus
from shared import database


@contextmanager
def domain_transaction(db, uid, fid):
    # Test/offline services keep their existing in-memory repositories.
    if not database.enabled() or getattr(db,'dialect',None)!='postgresql':
        with database.scoped(uid,fid):
            yield None
        return
    conn=db.connection
    previous=conn.row_factory
    token=database._tx.set(conn)
    try:
        with database.scoped(uid,fid), conn.transaction():
            conn.row_factory=dict_row
            conn._aimeal_user=conn._aimeal_fridge=''
            database._tell_user(conn)  # Existing aimeal_app role + fridge RLS.
            yield conn
    finally:
        conn.row_factory=previous
        database._tx.reset(token)
        if conn.info.transaction_status!=TransactionStatus.INERROR:
            conn.execute('RESET ROLE')
        conn._aimeal_user=conn._aimeal_fridge=''
