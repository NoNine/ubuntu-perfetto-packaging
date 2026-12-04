SELECT
  'system' AS trace_kind,
  (SELECT count(*) FROM sched_slice) AS sched_slice_rows,
  (SELECT count(*) FROM stats
   WHERE name GLOB '*data_loss*' AND value != 0) AS nonzero_data_loss_rows,
  (SELECT COALESCE(SUM(value), 0) FROM stats
   WHERE name GLOB '*data_loss*') AS data_loss_total,
  (SELECT COALESCE(SUM(value), 0) FROM stats
   WHERE name = 'ftrace_setup_errors') AS ftrace_setup_errors;
