SELECT
  'sdk' AS trace_kind,
  (SELECT count(*) FROM slice
   WHERE name = 'sdk_smoke_slice') AS sdk_slice_rows,
  (SELECT count(*) FROM counter c
   JOIN counter_track t ON c.track_id = t.id
   WHERE t.name = 'sdk_smoke_counter') AS sdk_counter_rows,
  (SELECT count(*) FROM stats
   WHERE name GLOB '*data_loss*' AND value != 0) AS nonzero_data_loss_rows,
  (SELECT COALESCE(SUM(value), 0) FROM stats
   WHERE name GLOB '*data_loss*') AS data_loss_total,
  (SELECT COALESCE(SUM(value), 0) FROM stats
   WHERE name = 'ftrace_setup_errors') AS ftrace_setup_errors;
