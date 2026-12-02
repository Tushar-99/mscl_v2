//! Nasdaq TotalView-ITCH 5.0 binary messages.
//!
//! * **Framing:** a file is a sequence of messages, each preceded by a 2-byte big-endian length.
//! * **Header:** type (1 byte), stock locate (2), tracking number (2), timestamp (6, ns since midnight).
//! * **Payload offsets** follow the ITCH 5.0 specification. They are the same offsets as BRACE `itch_filter.c`,
//!   whose rebuilds passed replay conformance RC-1 on 530 stock-days.

use std::io::{self, Read};

#[inline]
pub fn be16(p: &[u8]) -> u16 {
    u16::from_be_bytes([p[0], p[1]])
}
#[inline]
pub fn be32(p: &[u8]) -> u32 {
    u32::from_be_bytes([p[0], p[1], p[2], p[3]])
}
#[inline]
pub fn be48(p: &[u8]) -> u64 {
    (be16(p) as u64) << 32 | be32(&p[2..]) as u64
}
#[inline]
pub fn be64(p: &[u8]) -> u64 {
    u64::from_be_bytes([p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7]])
}

/// Specified length of each message type (bytes, without the 2-byte length prefix); None = unknown type.
pub fn expected_len(t: u8) -> Option<usize> {
    Some(match t {
        b'S' => 12,
        b'R' => 39,
        b'H' => 25,
        b'Y' => 20,
        b'L' => 26,
        b'V' => 35,
        b'W' => 12,
        b'K' => 28,
        b'J' => 35,
        b'h' => 21,
        b'A' => 36,
        b'F' => 40,
        b'E' => 31,
        b'C' => 36,
        b'X' => 23,
        b'D' => 19,
        b'U' => 35,
        b'P' => 44,
        b'Q' => 40,
        b'B' => 19,
        b'I' => 50,
        b'N' => 20,
        b'O' => 48,
        _ => return None,
    })
}

/// One message (borrowed) with typed accessors.
#[derive(Clone, Copy)]
pub struct Msg<'a>(pub &'a [u8]);

impl<'a> Msg<'a> {
    pub fn typ(&self) -> u8 {
        self.0[0]
    }
    pub fn locate(&self) -> u16 {
        be16(&self.0[1..])
    }
    pub fn tracking(&self) -> u16 {
        be16(&self.0[3..])
    }
    pub fn ts(&self) -> i64 {
        be48(&self.0[5..]) as i64
    }
    pub fn u8_at(&self, o: usize) -> u8 {
        self.0[o]
    }
    pub fn u32_at(&self, o: usize) -> u32 {
        be32(&self.0[o..])
    }
    pub fn u64_at(&self, o: usize) -> u64 {
        be64(&self.0[o..])
    }
    /// ASCII field with trailing spaces removed.
    pub fn text(&self, o: usize, n: usize) -> &'a str {
        std::str::from_utf8(&self.0[o..o + n]).unwrap_or("").trim_end_matches(' ')
    }
    /// Stock symbol of messages that carry one (R, H, Y, L, A, F, P, Q, I, N, J, h, K, O), else None.
    pub fn stock(&self) -> Option<&'a str> {
        let o = match self.typ() {
            b'R' | b'H' | b'Y' | b'J' | b'h' | b'N' | b'K' | b'O' => 11,
            b'L' => 15,
            b'A' | b'F' | b'P' => 24,
            b'Q' => 19,
            b'I' => 28,
            _ => return None,
        };
        Some(self.text(o, 8))
    }
}

/// Reads length-prefixed ITCH messages from any byte stream (e.g. a gzip decoder).
pub struct Reader<R: Read> {
    r: R,
    buf: Vec<u8>,
    /// Messages read so far (the next message's file sequence number).
    pub seq: u64,
    /// Bytes consumed, including length prefixes.
    pub bytes: u64,
}

impl<R: Read> Reader<R> {
    pub fn new(r: R) -> Self {
        Reader { r, buf: vec![0; 1 << 16], seq: 0, bytes: 0 }
    }

    /// The next message with its file sequence number (0, 1, …), or None at a clean end of stream. A truncated
    /// final message is an error.
    pub fn next_msg(&mut self) -> io::Result<Option<(u64, Msg<'_>)>> {
        let mut lb = [0u8; 2];
        match read_full(&mut self.r, &mut lb)? {
            0 => return Ok(None),
            2 => {}
            _ => return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "truncated length prefix")),
        }
        let n = u16::from_be_bytes(lb) as usize;
        if n == 0 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "zero-length message"));
        }
        if read_full(&mut self.r, &mut self.buf[..n])? != n {
            return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "truncated message"));
        }
        self.seq += 1;
        self.bytes += 2 + n as u64;
        Ok(Some((self.seq - 1, Msg(&self.buf[..n]))))
    }
}

/// Read until `buf` is full or the stream ends; returns the bytes read.
fn read_full<R: Read>(r: &mut R, buf: &mut [u8]) -> io::Result<usize> {
    let mut k = 0;
    while k < buf.len() {
        match r.read(&mut buf[k..]) {
            Ok(0) => break,
            Ok(n) => k += n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
    }
    Ok(k)
}

/// Builders of synthetic messages (tests and examples). Fields are big-endian, as on the wire.
pub mod build {
    fn header(t: u8, locate: u16, ts: i64, len: usize) -> Vec<u8> {
        let mut v = vec![0u8; len];
        v[0] = t;
        v[1..3].copy_from_slice(&locate.to_be_bytes());
        v[5..11].copy_from_slice(&(ts as u64).to_be_bytes()[2..]);
        v
    }
    fn stock(v: &mut [u8], o: usize, s: &str) {
        let mut b = [b' '; 8];
        b[..s.len()].copy_from_slice(s.as_bytes());
        v[o..o + 8].copy_from_slice(&b);
    }
    pub fn system(code: u8, ts: i64) -> Vec<u8> {
        let mut v = header(b'S', 0, ts, 12);
        v[11] = code;
        v
    }
    pub fn directory(locate: u16, ts: i64, sym: &str, round_lot: u32) -> Vec<u8> {
        let mut v = header(b'R', locate, ts, 39);
        stock(&mut v, 11, sym);
        v[19] = b'Q';
        v[20] = b'N';
        v[21..25].copy_from_slice(&round_lot.to_be_bytes());
        v[25] = b'N';
        v[32] = b'1';
        v
    }
    pub fn trading_action(locate: u16, ts: i64, sym: &str, state: u8) -> Vec<u8> {
        let mut v = header(b'H', locate, ts, 25);
        stock(&mut v, 11, sym);
        v[19] = state;
        v[21..25].copy_from_slice(b"    ");
        v
    }
    #[allow(clippy::too_many_arguments)]
    pub fn add(
        locate: u16,
        ts: i64,
        r: u64,
        side: u8,
        shares: u32,
        sym: &str,
        price: u32,
        mpid: Option<&str>,
    ) -> Vec<u8> {
        let mut v = header(if mpid.is_some() { b'F' } else { b'A' }, locate, ts, if mpid.is_some() { 40 } else { 36 });
        v[11..19].copy_from_slice(&r.to_be_bytes());
        v[19] = side;
        v[20..24].copy_from_slice(&shares.to_be_bytes());
        stock(&mut v, 24, sym);
        v[32..36].copy_from_slice(&price.to_be_bytes());
        if let Some(m) = mpid {
            v[36..40].copy_from_slice(&m.as_bytes()[..4]);
        }
        v
    }
    pub fn exec(locate: u16, ts: i64, r: u64, shares: u32, matchno: u64) -> Vec<u8> {
        let mut v = header(b'E', locate, ts, 31);
        v[11..19].copy_from_slice(&r.to_be_bytes());
        v[19..23].copy_from_slice(&shares.to_be_bytes());
        v[23..31].copy_from_slice(&matchno.to_be_bytes());
        v
    }
    pub fn exec_price(locate: u16, ts: i64, r: u64, shares: u32, matchno: u64, printable: u8, price: u32) -> Vec<u8> {
        let mut v = header(b'C', locate, ts, 36);
        v[11..19].copy_from_slice(&r.to_be_bytes());
        v[19..23].copy_from_slice(&shares.to_be_bytes());
        v[23..31].copy_from_slice(&matchno.to_be_bytes());
        v[31] = printable;
        v[32..36].copy_from_slice(&price.to_be_bytes());
        v
    }
    pub fn cancel(locate: u16, ts: i64, r: u64, shares: u32) -> Vec<u8> {
        let mut v = header(b'X', locate, ts, 23);
        v[11..19].copy_from_slice(&r.to_be_bytes());
        v[19..23].copy_from_slice(&shares.to_be_bytes());
        v
    }
    pub fn delete(locate: u16, ts: i64, r: u64) -> Vec<u8> {
        let mut v = header(b'D', locate, ts, 19);
        v[11..19].copy_from_slice(&r.to_be_bytes());
        v
    }
    pub fn replace(locate: u16, ts: i64, old: u64, new: u64, shares: u32, price: u32) -> Vec<u8> {
        let mut v = header(b'U', locate, ts, 35);
        v[11..19].copy_from_slice(&old.to_be_bytes());
        v[19..27].copy_from_slice(&new.to_be_bytes());
        v[27..31].copy_from_slice(&shares.to_be_bytes());
        v[31..35].copy_from_slice(&price.to_be_bytes());
        v
    }
    #[allow(clippy::too_many_arguments)]
    pub fn trade(locate: u16, ts: i64, r: u64, side: u8, shares: u32, sym: &str, price: u32, matchno: u64) -> Vec<u8> {
        let mut v = header(b'P', locate, ts, 44);
        v[11..19].copy_from_slice(&r.to_be_bytes());
        v[19] = side;
        v[20..24].copy_from_slice(&shares.to_be_bytes());
        stock(&mut v, 24, sym);
        v[32..36].copy_from_slice(&price.to_be_bytes());
        v[36..44].copy_from_slice(&matchno.to_be_bytes());
        v
    }
    pub fn cross(locate: u16, ts: i64, shares: u64, sym: &str, price: u32, matchno: u64, cross_type: u8) -> Vec<u8> {
        let mut v = header(b'Q', locate, ts, 40);
        v[11..19].copy_from_slice(&shares.to_be_bytes());
        stock(&mut v, 19, sym);
        v[27..31].copy_from_slice(&price.to_be_bytes());
        v[31..39].copy_from_slice(&matchno.to_be_bytes());
        v[39] = cross_type;
        v
    }
    /// Frame messages with their 2-byte length prefixes.
    pub fn frame(msgs: &[Vec<u8>]) -> Vec<u8> {
        let mut out = Vec::new();
        for m in msgs {
            out.extend_from_slice(&(m.len() as u16).to_be_bytes());
            out.extend_from_slice(m);
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reader_and_accessors() {
        let msgs = vec![
            build::system(b'O', 10),
            build::directory(7, 20, "AMD", 100),
            build::add(7, 30, 11, b'B', 100, "AMD", 2_201_500, None),
            build::add(7, 31, 12, b'S', 40, "AMD", 2_202_000, Some("GSCO")),
            build::exec_price(7, 40, 11, 30, 99, b'Y', 2_201_400),
        ];
        let data = build::frame(&msgs);
        let mut r = Reader::new(&data[..]);
        let mut seen = Vec::new();
        while let Some((_, m)) = r.next_msg().unwrap() {
            assert_eq!(Some(m.0.len()), expected_len(m.typ()));
            seen.push((m.typ(), m.locate(), m.ts(), m.stock().map(str::to_owned)));
            if m.typ() == b'F' {
                assert_eq!(m.text(36, 4), "GSCO");
                assert_eq!(m.u32_at(32), 2_202_000);
            }
            if m.typ() == b'C' {
                assert_eq!(
                    (m.u64_at(11), m.u32_at(19), m.u64_at(23), m.u8_at(31), m.u32_at(32)),
                    (11, 30, 99, b'Y', 2_201_400)
                );
            }
        }
        assert_eq!(r.seq, 5);
        assert_eq!(seen[1], (b'R', 7, 20, Some("AMD".into())));
        assert_eq!(seen[2].3.as_deref(), Some("AMD"));
        assert_eq!(seen[0].3, None);
    }

    #[test]
    fn truncated_stream_is_an_error() {
        let mut data = build::frame(&[build::delete(1, 5, 3)]);
        data.truncate(data.len() - 1);
        let mut r = Reader::new(&data[..]);
        assert!(r.next_msg().is_err());
    }
}
