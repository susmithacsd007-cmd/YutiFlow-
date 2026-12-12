"""Read models for the PostgreSQL frontend; mutations use existing guarded APIs."""
from fastapi import APIRouter, Depends
from sqlalchemy import text
from backend_pg.api.prototype import tenant, fail
from backend_pg.api.member_work import member_transaction
from backend_pg.api import planned_orders, production

router = APIRouter()


@router.get('/workflow/options')
def options(data=Depends(tenant)):
    db, scope = data
    catalogue = db.execute(text('''
        SELECT p.name AS product,a.variant_name AS variant,a.id AS variant_id,v.id AS version_id,
          v.version_no,v.finished_unit,t.id AS task_id,t.name AS task,t.proposed_pay
        FROM product_versions v JOIN product_variants a ON a.id=v.variant_id AND a.shg_id=v.shg_id
        JOIN products p ON p.id=v.product_id AND p.shg_id=v.shg_id
        JOIN product_tasks t ON t.product_version_id=v.id
        WHERE v.shg_id=:shg AND v.status='published' AND v.planning IS NOT NULL
          AND v.archived_at IS NULL AND p.archived_at IS NULL AND a.is_active
          AND t.kind='active' AND t.is_final AND t.predecessor_id IS NULL
          AND t.proposed_pay->>'basis'='piece' AND t.proposed_pay->>'piece_basis'='starts'
          AND (SELECT count(*) FROM product_tasks x WHERE x.product_version_id=v.id)=1
        ORDER BY p.name,a.variant_name,v.version_no
    '''), scope).mappings()
    return {'catalogue': [dict(row) for row in catalogue],
            'locations': [dict(row) for row in db.execute(text('SELECT id,name FROM stock_locations WHERE shg_id=:shg ORDER BY id'),scope).mappings()],
            'policies': list(db.execute(text('SELECT * FROM yf40_policies()')).scalars())}


@router.get('/workflow/orders')
def orders(data=Depends(tenant)):
    db,scope=data
    return [dict(row) for row in db.execute(text('''SELECT id,order_no,customer_name,due_at,status,current_version
        FROM orders WHERE shg_id=:shg AND planning_location_id IS NOT NULL ORDER BY id DESC LIMIT 200'''),scope).mappings()]


@router.get('/workflow/orders/{order_id}')
def order(order_id:int,data=Depends(tenant)):
    db,_=data
    snapshot=planned_orders.get_order(order_id,data)
    workspace=db.execute(text('SELECT yf40_workspace(:id)'),{'id':order_id}).scalar_one()
    if workspace is None:
        fail(404,'planned_order_not_found','Planned order not found.')
    return {**workspace,'order':snapshot,'quotes':planned_orders.quotes(order_id,data),
            'evaluations':planned_orders.evaluations(order_id,data),'progress':production.progress(order_id,data)}


@router.get('/me/work-batches')
def batches(db=Depends(member_transaction)):
    return list(db.execute(text('SELECT * FROM yf40_my_batches()')).scalars())


@router.get('/workflow/pay-decisions')
def pay_decisions(data=Depends(tenant)):
    return list(data[0].execute(text('SELECT * FROM yf40_pay_decisions()')).scalars())


@router.get('/me/pay-decisions')
def my_pay_decisions(db=Depends(member_transaction)):
    return list(db.execute(text('SELECT * FROM yf40_pay_decisions()')).scalars())


@router.get('/me/payout-ballots')
def my_ballots(db=Depends(member_transaction)):
    return list(db.execute(text('SELECT * FROM yf40_my_ballots()')).scalars())
