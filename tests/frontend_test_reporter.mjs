// Use the same per-file and overall counts as the Node test runner.
export default async function* testSummaries(events) {
  for await (const { type, data } of events) {
    if (type !== 'test:summary') continue;
    const { passed, failed, cancelled, skipped, todo } = data.counts;
    yield `${JSON.stringify({
      file: data.file ?? null,
      passed,
      failed: failed + cancelled,
      skipped: skipped + todo,
    })}\n`;
  }
}
