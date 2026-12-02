#!/usr/bin/env node
/**
 * Kedou (kedou.life) subtitle extract client.
 *
 * The site encrypts POST bodies with:
 *   1. AES-128-CBC(JSON body, key = RSA-public-decrypt(k2), fixed IV)
 *   2. JSEncrypt-style RSA PKCS#1 v1.5 encryption with k1 (custom padding,
 *      NOT identical to node:crypto's RSA_PKCS1_PADDING).
 *
 * This helper is self-contained (Node built-ins only) and prints the API JSON
 * response to stdout. Usage:
 *   node kedou_client.mjs "<video_url>" [locale]
 */

import crypto from "node:crypto";

const API = "https://www.kedou.life/api";
const IV_BASE64 = "a2Vkb3VAODk4OSE2MzIzMw==";
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36";

async function getKeys() {
  const res = await fetch(`${API}/auth/keys`, {
    headers: { "User-Agent": UA, KdSystem: "Kedou", Accept: "application/json" },
    signal: AbortSignal.timeout(30000),
  });
  const data = await res.json();
  if (data.code !== 200 || !data.data?.k1 || !data.data?.k2) {
    throw new Error(`kedou keys failed: ${JSON.stringify(data).slice(0, 200)}`);
  }
  return data.data;
}

function jsePadding(message, modulusBytes) {
  // Mirrors JSEncrypt's de(): 0x00 0x02 <non-zero random> 0x00 <message>
  const msg = [...Buffer.from(message, "utf8")];
  if (modulusBytes < msg.length + 11) throw new Error("message too long for RSA");
  const buf = new Array(modulusBytes).fill(0);
  let t = modulusBytes;
  for (let i = msg.length - 1; i >= 0 && t > 0; i--) buf[--t] = msg[i];
  buf[--t] = 0;
  while (t > 2) {
    let byte = 0;
    while (byte === 0) byte = crypto.randomBytes(1)[0];
    buf[--t] = byte;
  }
  buf[--t] = 2;
  buf[--t] = 0;
  return BigInt("0x" + Buffer.from(buf).toString("hex"));
}

function jsePublicEncrypt(text, pem) {
  const key = crypto.createPublicKey(pem);
  const jwk = key.export({ format: "jwk" });
  const n = BigInt("0x" + Buffer.from(jwk.n, "base64url").toString("hex"));
  const e = BigInt("0x" + Buffer.from(jwk.e, "base64url").toString("hex"));
  const k = Math.ceil(n.toString(2).length / 8);
  const chunks = text.match(/.{1,117}/g) || [];
  let hex = "";
  for (const chunk of chunks) {
    const m = jsePadding(chunk, k);
    hex += (m ** e % n).toString(16).padStart(k * 2, "0");
  }
  return Buffer.from(hex, "hex").toString("base64");
}

function buildPayload(url, keys) {
  const pem = "-----BEGIN PUBLIC KEY-----\n" +
    keys.k1.match(/.{1,64}/g).join("\n") + "\n-----END PUBLIC KEY-----";
  const aesKey = crypto
    .publicDecrypt(
      { key: pem, padding: crypto.RSA_PKCS1_PADDING },
      Buffer.from(keys.k2, "base64")
    )
    .toString("utf8");
  const cipher = crypto.createCipheriv(
    "aes-128-cbc", Buffer.from(aesKey, "utf8"), Buffer.from(IV_BASE64, "base64")
  );
  const body = JSON.stringify({ url });
  const aesB64 = Buffer.concat([
    cipher.update(body, "utf8"), cipher.final(),
  ]).toString("base64");
  return jsePublicEncrypt(aesB64, pem);
}

async function extract(url, retries = 3) {
  let lastError;
  for (let attempt = 1; attempt <= retries; attempt++) {
    try {
      const keys = await getKeys();
      const payload = buildPayload(url, keys);
      const res = await fetch(`${API}/video/subtitleExtract`, {
        method: "POST",
        headers: {
          "User-Agent": UA,
          KdSystem: "Kedou",
          "Content-Type": "application/json",
          Referer: "https://www.kedou.life/caption/subtitle/bilibili",
        },
        body: payload,
        signal: AbortSignal.timeout(180000),
      });
      const data = await res.json();
      if (data.code === 200) return data;
      // 530 = key mismatch / decryption failure: refresh keys and retry.
      lastError = new Error(`kedou code ${data.code}: ${data.message}`);
      if (data.code !== 530) throw lastError;
    } catch (err) {
      lastError = err;
    }
    await new Promise((r) => setTimeout(r, 1500 * attempt));
  }
  throw lastError;
}

const url = process.argv[2];
if (!url) {
  console.error("Usage: node kedou_client.mjs <video_url>");
  process.exit(2);
}
try {
  const data = await extract(url);
  process.stdout.write(JSON.stringify(data));
} catch (err) {
  console.error(`kedou_client failed: ${err.message}`);
  process.exit(1);
}
