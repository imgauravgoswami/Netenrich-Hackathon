from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import db
import wallet_service
from wallet_service import InvalidRequest, NotFound

db.init_db(db.DB_PATH)
app = FastAPI()


class CreateUserBody(BaseModel):
    name: str
    type: str


class AddMoneyBody(BaseModel):
    amount: int


class TransferBody(BaseModel):
    from_id: int
    to_id: int
    amount: int


class PayBody(BaseModel):
    user_id: int
    merchant_id: int
    amount: int


def call_service(func, *args, **kwargs):
    # Turn service errors into HTTP status codes in one place.
    try:
        return func(*args, **kwargs)
    except NotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except InvalidRequest as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/users")
def create_user(body: CreateUserBody):
    return call_service(wallet_service.create_user, body.name, body.type)


@app.get("/users/{user_id}/balance")
def get_balance(user_id: int):
    return call_service(wallet_service.get_balance, user_id)


@app.post("/users/{user_id}/add-money")
def add_money(user_id: int, body: AddMoneyBody, idempotency_key: str = Header()):
    return call_service(wallet_service.add_money, user_id, body.amount, idempotency_key)


@app.post("/transfer")
def transfer(body: TransferBody, idempotency_key: str = Header()):
    return call_service(wallet_service.transfer, body.from_id, body.to_id, body.amount,
                        idempotency_key, receiver_type="user")


@app.post("/pay")
def pay_merchant(body: PayBody, idempotency_key: str = Header()):
    return call_service(wallet_service.transfer, body.user_id, body.merchant_id, body.amount,
                        idempotency_key, receiver_type="merchant")


@app.get("/users/{user_id}/history")
def get_history(user_id: int):
    return call_service(wallet_service.get_history, user_id)
