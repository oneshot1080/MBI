import assert from "node:assert/strict";

import { reportFilename } from "../src/lib/report_filename.ts";

assert.equal(
  reportFilename("MTI-0809202601", "Cảnh báo về các lỗ hổng mới trên MikroTik RouterOS"),
  "[MTI-0809202601] Cảnh báo về các lỗ hổng mới trên MikroTik RouterOS.docx",
);
assert.equal(
  reportFilename("MTI:01", "BlueMoon / Chrome"),
  "[MTI_01] BlueMoon _ Chrome.docx",
);
assert.equal(reportFilename("", ""), "[Báo cáo] Báo cáo.docx");
