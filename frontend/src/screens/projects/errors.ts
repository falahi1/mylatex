import { ApiError } from "../../api/client";

export function errorText(e: unknown): string {
  return e instanceof ApiError ? e.message : "Something went wrong.";
}

export function joinPath(dir: string, name: string): string {
  return dir.replace(/[\\/]+$/, "") + "\\" + name;
}

export function folderName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
}
