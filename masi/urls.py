from django.urls import path
from . import web
urlpatterns = [
    path('',web.landing),
    path("healthz",web.health),
    path("api/csrf",web.csrf),
    path("api/login",web.signin),
    path("api/logout",web.signout),
    path("api/register",web.register),
    path("api/verify",web.verify),
    path("api/resend",web.resend),
    path("api/forgot",web.forgot),
    path("api/reset-password",web.reset_password),
    path("api/slots",web.slots),
    path("api/month",web.month_days),
    path("api/prices",web.public_prices),
    path("api/teacher/prices",web.teacher_prices),
    path("api/bookings",web.bookings),
    path("api/bookings/<int:pk>/cancel",web.cancel),
    path("api/bookings/<int:pk>/attendance",web.attendance),
    path("api/teacher/window",web.window),
    path("api/teacher/slots",web.teacher_slots),
    path("api/teacher/bookings",web.teacher_bookings),
]
