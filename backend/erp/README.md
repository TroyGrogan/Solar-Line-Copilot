# Mock ERP

A small NetSuite-style REST service. The sync job pulls work orders and pushes finished-module counts back. The API talks to it through an interface, so a real NetSuite client could replace the mock.

Replaces in the API: `ERP_STATUS` in `backend/api/app/sample_data.py`.
