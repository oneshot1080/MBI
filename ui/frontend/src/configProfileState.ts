interface NamedConfigFile {
  name: string;
}

export function chooseProfileConfigFile<T extends NamedConfigFile>(
  requestedProfile: string,
  activeProfile: string,
  files: T[],
  previousFileName: string,
): T | null {
  if (requestedProfile !== activeProfile) return null;
  return files.find((file) => file.name === previousFileName) || files[0] || null;
}
