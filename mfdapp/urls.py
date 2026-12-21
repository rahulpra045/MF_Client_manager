"""
URL configuration for mfdapp project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from django.contrib.auth import views as auth_views
from clients import views as client_views
from risk import views as risk_views
from imports import views as import_views
from portfolio import views as portfolio_views
from reviews import views as review_views
from unsuitability import views as unsuit_views
from schemes import views as scheme_views
from proposals import views as prop_views
from agreements import views as agr_views
from tasks import views as task_views
from servicereq import views as sr_views
from comms import views as comms_views
from reports import views as reports_views
from core import views as core_views

urlpatterns = [
    path('setup/', core_views.setup, name='setup'),
    path('updates/', core_views.updates_page, name='updates_page'),
    path('updates/status/', core_views.updates_status, name='updates_status'),
    path('updates/check/', core_views.updates_check, name='updates_check'),
    path('updates/install/', core_views.updates_install, name='updates_install'),
    path('updates/progress/', core_views.updates_progress, name='updates_progress'),
    path('updates/settings/', core_views.updates_settings, name='updates_settings'),
    path('', reports_views.home, name='dashboard'),
    path('logout/', auth_views.LogoutView.as_view(next_page='/login/'), name='logout'),
    path('clients/', client_views.client_list, name='client_list'),
    path('clients/new/', client_views.client_new, name='client_new'),
    path('clients/<int:pk>/edit/', client_views.client_edit, name='client_edit'),
    path('clients/<int:pk>/onboarding/', client_views.onboarding, name='client_onboarding'),
    path('clients/<int:pk>/goals/', client_views.goals, name='client_goals'),
    path('login/', core_views.AppLoginView.as_view(template_name='core/login.html', redirect_authenticated_user=True), name='login'),
    path('clients/<int:pk>/timeline/', client_views.timeline, name='client_timeline'),
    path('clients/<int:pk>/risk/', risk_views.risk_home, name='risk_home'),
    path('clients/<int:pk>/risk/new/', risk_views.risk_new, name='risk_new'),
    path('clients/<int:pk>/risk/<int:version>/report/', risk_views.risk_report, name='risk_report'),
    path('imports/', import_views.upload, name='import_upload'),
    path('imports/<int:pk>/', import_views.detail, name='import_detail'),
    path('imports/template/<str:kind>/', import_views.template_file, name='import_template'),
    path('clients/<int:pk>/portfolio/', portfolio_views.portfolio_view, name='client_portfolio'),
    path('clients/<int:pk>/reviews/', review_views.reviews_home, name='reviews_home'),
    path('clients/<int:pk>/reviews/add/', review_views.review_add, name='review_add'),
    path('reviews/due/', review_views.due, name='reviews_due'),
    path('unsuitability/', unsuit_views.case_list, name='unsuitability_list'),
    path('unsuitability/scan/', unsuit_views.scan, name='unsuitability_scan'),
    path('unsuitability/<int:pk>/', unsuit_views.case_detail, name='unsuitability_detail'),
    path('schemes/compare/', scheme_views.compare_view, name='scheme_compare'),
    path('schemes/compare/save/', scheme_views.compare_save, name='scheme_compare_save'),
    path('schemes/compare/saved/<int:pk>/', scheme_views.compare_saved, name='scheme_compare_saved'),
    path('proposals/', prop_views.proposal_list, name='proposal_list'),
    path('proposals/<int:pk>/', prop_views.proposal_detail, name='proposal_detail'),
    path('clients/<int:pk>/proposals/new/', prop_views.proposal_new, name='proposal_new'),
    path('clients/<int:pk>/agreements/', agr_views.agreements_home, name='agreements_home'),
    path('tasks/', task_views.task_list, name='task_list'),
    path('requests/', sr_views.request_list, name='request_list'),
    path('requests/<int:pk>/', sr_views.request_detail, name='request_detail'),
    path('clients/<int:pk>/requests/new/', sr_views.request_new, name='request_new'),
    path('complaints/', sr_views.complaint_list, name='complaint_list'),
    path('complaints/<int:pk>/', sr_views.complaint_detail, name='complaint_detail'),
    path('clients/<int:pk>/complaints/new/', sr_views.complaint_new, name='complaint_new'),
    path('comms/outbox/', comms_views.outbox, name='outbox'),
    path('comms/compose/', comms_views.compose, name='compose'),
    path('comms/templates/<int:pk>/preview/', comms_views.template_preview, name='template_preview'),
    path('comms/campaigns/', comms_views.campaigns, name='campaigns'),
    path('comms/campaigns/<int:pk>/', comms_views.campaign_detail, name='campaign_detail'),
    path('tools/risk-remap/', risk_views.remap_tool, name='risk_remap'),
    path('documents/version/<int:version_id>/download/', client_views.download, name='doc_download'),
    path('admin/', admin.site.urls),
]
