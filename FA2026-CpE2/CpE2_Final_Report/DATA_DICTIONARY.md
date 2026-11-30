# Data dictionary

## Live session log: demo_live/logs/session_YYYYMMDD_HHMMSS.csv (one row per packet the monitor handled)
| Column | Type / unit | Meaning; missing-data coding |
| --- | --- | --- |
| host_time | HH:MM:SS.mmm, laptop clock | arrival time (date is in the file name) |
| seq | integer | batch number within a boot |
| board_ms | ms, board clock | time of the first sample |
| status | normal / suspicious / rejected | monitor verdict |
| integrity | text | signature result |
| fresh | text | freshness result; empty if the signature failed |
| load_kg, position, pwm | kg; PL/PC/PR; 0-255 | operator-entered test condition |
| strain_left, strain_right | raw HX711 counts | batch median (historical column name: a load-cell reading, not strain); empty = no value |
| accel_rms_g | g | z-axis dynamic RMS over the batch |
| temp_c | C | right-cell probe; the column shows a different probe if that one is suspicious |
| humidity | %RH | empty for the CC3220SF board (no sensor) |
| z_left, z_right, z_accel, z_temp | tolerances | (value - expected) / tolerance; empty = not scored |
| alert | text | alert category; empty = none |
| layers | text | detection layers that fired, `;` separated |
| relay | text | relay mode at that moment (`pass` = untouched) |

## dt-batch packet
See Table "dt-batch packet fields" in the report and `demo_live/dtbatch.py`.

## Report result files (results/)
| File | One row per | Main columns |
| --- | --- | --- |
| twin_heldout_runs.csv | held-out run and cell | train_day, test_day, test_id, position, load_kg, cell, measured, predicted, error (counts), abs_pct (%), within_2tol |
| twin_heldout_metrics.csv | direction and cell | n, mae, rmse, bias (counts), median_abs_pct (%), within_2tol (share) |
| twin_insample_metrics.csv | channel | n, mae, rmse (counts; g for accel). In-sample |
| twin_temperature_correction.csv | 10/9 run and variant | temp_right_C, correction, measured, expected, residual (counts), z |
| live_signature_failures.csv | session log | rows, signature_failures, failures_while_pass |
| live_honest_by_channel.csv | channel | packets, single_packet_over_3.2, window_over_4.6, median_z, p99_abs_z |
| live_attack_segments.csv | attack segment | start, mode, packets, intended_layer, packets_flagged_by_layer, first_flag_packet, rejected |
| report_summary.json | - | temperature coefficient, honest-window and first-contact summaries |

ME-2 file columns are defined by the ME team; this project reads them without modifying the raw files.
