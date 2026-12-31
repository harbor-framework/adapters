// Confirm the reference answer of question 1 on the current code.
const Launcher = require('/app/lib/launcher.js');
const input = 'Fire*fox\t (Beta)';
const step1 = input.replace(/[\/\\:*?"<>|()]/g, '_');
console.log('after the first replace:', JSON.stringify(step1));
console.log('final result:', JSON.stringify(Launcher.sanitizeLauncherName(input)));
