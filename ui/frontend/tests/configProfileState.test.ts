import { chooseProfileConfigFile } from '../src/configProfileState.ts';

const files = [
  { name: 'service.toml' },
  { name: 'runtime.toml' },
];

if (chooseProfileConfigFile('sni', 'mti', files, 'service.toml') !== null) throw new Error('stale profile response was accepted');
if (chooseProfileConfigFile('sni', 'sni', files, 'runtime.toml')?.name !== 'runtime.toml') throw new Error('selected file was not preserved');
if (chooseProfileConfigFile('sni', 'sni', files, 'missing.toml')?.name !== 'service.toml') throw new Error('fallback file was not selected');
