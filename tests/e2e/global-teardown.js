import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";

export default async function globalTeardown(config) {
  for (const databasePath of config.metadata.e2eDatabasePaths) {
    const resolvedPath = path.resolve(databasePath);
    const tempDirectory = path.resolve(os.tmpdir());
    const filename = path.basename(resolvedPath);
    if (
      path.dirname(resolvedPath) !== tempDirectory
      || !/^navidrome-stat-e2e-(?:real-)?\d+\.sqlite$/.test(filename)
    ) {
      throw new Error(`Refusing to remove unexpected E2E database: ${resolvedPath}`);
    }

    await Promise.all(
      ["", "-wal", "-shm", ".lock"].map((suffix) =>
        fs.rm(`${resolvedPath}${suffix}`, { force: true }),
      ),
    );
  }
};
