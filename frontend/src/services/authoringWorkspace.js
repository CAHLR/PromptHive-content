/** Restore only a loaded workspace for the same spreadsheet and lesson positions. */
export function canRestoreAuthoringWorkspace(saved, sheetId, sheetTitles) {
  const workspace = saved?.workspace;
  const selected = workspace?.selectedSheetTitleIndexes;
  return Boolean(
    sheetId && saved?.sheetId === sheetId &&
    Array.isArray(workspace?.selectedSheetData) && workspace.selectedSheetData.length &&
    Array.isArray(workspace?.colHeaders) && workspace.colHeaders.length &&
    Array.isArray(selected) && selected.length && Array.isArray(sheetTitles) &&
    selected.every(index => Number.isInteger(index) && index >= 0 &&
      typeof workspace.sheetTitles?.[index] === 'string' &&
      workspace.sheetTitles[index] === sheetTitles[index])
  );
}
