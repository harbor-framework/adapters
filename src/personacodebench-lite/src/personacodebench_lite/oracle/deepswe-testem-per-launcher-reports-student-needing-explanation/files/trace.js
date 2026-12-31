// Follow the example name through the original code.
const Launcher = require('/app/lib/launcher.js');
const ReportFile = require('/app/lib/utils/report-file.js');
const input = 'Chrome/Headless  Stable';
const launcher = new Launcher(input, { protocol: 'browser' }, { get() {} });
console.log('launcher.name:', JSON.stringify(launcher.name));
console.log('typeof Launcher.sanitizeLauncherName:', typeof Launcher.sanitizeLauncherName);
try {
  Launcher.sanitizeLauncherName(input);
} catch (error) {
  console.log('call result:', String(error));
}
const report = new ReportFile('/tmp/out-<launcher>.tap');
console.log('report file for /tmp/out-<launcher>.tap:', report.file);
report.close();
