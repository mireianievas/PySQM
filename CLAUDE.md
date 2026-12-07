# PySQM

Questo progetto utilizza la skill `general-dev` per le linee guida di sviluppo; utilizzala anche per tutte le modifiche future, in modo da mantenere uno stile di sviluppo coerente.

Questo progetto utilizza la skill `docker-dev` per le linee guida di sviluppo; utilizzala anche per tutte le modifiche future, in modo da mantenere uno stile di sviluppo coerente.

## Notes

- The `.dat` output (header template, record format, file names and directories) follows the NSBM community standard and must stay byte-for-byte compatible: `tests/test_datafile.py` pins it.
- The statistics file (`pysqm/summary.py`) keeps the columns of the old PySQM `Statistics_*.dat`; `tests/test_summary.py` pins a real night against an independent numpy/pyephem computation.
- Only the SQM-LE (network) is supported; configuration comes only from `PYSQM_*` environment variables (`pysqm/settings.py`, documented in `README.md` and `app.env.example`).
