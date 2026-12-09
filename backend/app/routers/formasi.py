"""
app/routers/formasi.py
Endpoint untuk fitur "Simulator Alokasi Formasi".
Daftarkan di main.py:
    from app.routers import formasi
    app.include_router(formasi.router)
"""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import formasi_service

router = APIRouter(tags=["Simulator Alokasi Formasi"])


@router.post("/api/formasi/aco")
def formasi_aco(
    kuota: int = Query(2100, ge=50, le=100000),
    semut: int = Query(30, ge=5, le=100),
    iterasi: int = Query(60, ge=10, le=300),
    alfa: float = Query(1.0, ge=0, le=5),
    beta: float = Query(4.0, ge=0, le=10),
    rho: float = Query(0.1, gt=0, lt=1),
    db: Session = Depends(get_db),
):
    return formasi_service.jalankan_aco(db, kuota, semut, iterasi, alfa, beta, rho)


@router.post("/api/formasi/ga")
def formasi_ga(
    kuota: int = Query(2100, ge=50, le=100000),
    populasi: int = Query(100, ge=10, le=300),
    generasi: int = Query(200, ge=10, le=500),
    mutasi: float = Query(10, ge=0, le=100),
    db: Session = Depends(get_db),
):
    return formasi_service.jalankan_ga(db, kuota, populasi, generasi, mutasi)


@router.post("/api/formasi/sa")
def formasi_sa(
    kuota: int = Query(2100, ge=50, le=100000),
    suhu_awal: float = Query(1000, ge=1, le=10000),
    laju_pendinginan: float = Query(0.95, gt=0.5, lt=1),
    iterasi: int = Query(250, ge=10, le=1000),
    db: Session = Depends(get_db),
):
    return formasi_service.jalankan_sa(db, kuota, suhu_awal, laju_pendinginan, iterasi)


@router.post("/api/formasi/bandingkan")
def formasi_bandingkan(kuota: int = Query(2100, ge=50, le=100000), db: Session = Depends(get_db)):
    return formasi_service.jalankan_bandingkan(db, kuota)


class SensitivitasRequest(BaseModel):
    algoritma: Literal["aco", "ga", "sa"]
    kuota_list: list[int] = Field(min_length=1, max_length=10)
    # parameter opsional (dipakai kalau algoritma = aco / ga / sa)
    semut: int | None = Field(None, ge=5, le=100)
    iterasi_aco: int | None = Field(None, ge=10, le=300)
    alfa: float | None = Field(None, ge=0, le=5)
    beta: float | None = Field(None, ge=0, le=10)
    rho: float | None = Field(None, gt=0, lt=1)
    populasi: int | None = Field(None, ge=10, le=300)
    generasi: int | None = Field(None, ge=10, le=500)
    mutasi: float | None = Field(None, ge=0, le=100)
    suhu_awal: float | None = Field(None, ge=1, le=10000)
    laju_pendinginan: float | None = Field(None, gt=0.5, lt=1)
    iterasi: int | None = Field(None, ge=10, le=1000)


@router.post("/api/formasi/sensitivitas")
def formasi_sensitivitas(body: SensitivitasRequest, db: Session = Depends(get_db)):
    parameter = body.model_dump(exclude={"algoritma", "kuota_list"}, exclude_none=True)
    return formasi_service.jalankan_sensitivitas(db, body.algoritma, body.kuota_list, parameter)