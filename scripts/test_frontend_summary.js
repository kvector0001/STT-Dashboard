"use strict";

const fs = require("fs");
const vm = require("vm");
const assert = require("node:assert/strict");


function extractFunction(source, name) {
  const start = source.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`${name}() not found`);
  const bodyStart = source.indexOf("{", start);
  let depth = 0;
  for (let index = bodyStart; index < source.length; index += 1) {
    if (source[index] === "{") depth += 1;
    if (source[index] === "}") depth -= 1;
    if (depth === 0) return source.slice(start, index + 1);
  }
  throw new Error(`${name}() closing brace not found`);
}


const source = fs.readFileSync("index.html", "utf8");
const summarizeSource = extractFunction(source, "summarize");
const stocks = [
  { quantity: 1, buy_avg: 90, ltp: 110, ret_1m: 10 },
  { quantity: 100, buy_avg: 100, ltp: 100, ret_1m: null },
];
const context = { stocks };
vm.runInNewContext(`${summarizeSource}; result = summarize(stocks);`, context);

if (Math.abs(context.result.m1Pct - 10) > 1e-9) {
  throw new Error(`Expected 10% from the one valid holding, got ${context.result.m1Pct}%`);
}
console.log("PASS null returns are excluded from summary weighting");

const newsSource = fs.readFileSync("news.html", "utf8");
const classifyHeadline = vm.runInNewContext(
  `${extractFunction(newsSource, "classifyNewsHeadline")}; classifyNewsHeadline;`
);
const headlines = [
  ["Company Q1 net profit jumps 14%, revenue grows 35%", "positive"],
  ["Company secures six-year global supply contract", "positive"],
  ["Company wins \u20b9300 crore order", "positive"],
  ["Promoter releases pledge on 50 lakh shares", "positive"],
  ["Quarterly loss narrows to Rs 5 crore", "positive"],
  ["Company debt falls 20% after repayment", "positive"],
  ["Court says penalty has been quashed", "positive"],
  ["Company receives USFDA approval", "positive"],
  ["Company credit rating upgraded", "positive"],
  ["Company shares fall after a block deal", "negative"],
  ["Company profit falls 20% but revenue grows 35%", "negative"],
  ["Company reports a net loss of Rs 5 crore", "negative"],
  ["Company net loss widens in Q1", "negative"],
  ["Company signs supply contract; shares slip", "negative"],
  ["Promoter pledges shares for debt cover", "negative"],
  ["Company receives a tax demand notice", "negative"],
  ["Company board meeting scheduled next week", "neutral"],
  ["Company acquires stake in another company", "neutral"],
  ["Company denies fraud", "neutral"],
  ["Company reports no penalty", "neutral"],
  ["Company denies fraud but SEBI probe continues", "negative"],
  ["", "neutral"],
];
for (const [headline, expected] of headlines) {
  assert.equal(classifyHeadline(headline), expected, headline);
}
console.log(`PASS ${headlines.length} headline sentiment cases, including mixed tone and reversals`);