//! Minimal reader for NumPy `.npz` archives (as written by `np.savez_compressed`) — enough for the LOBSTER-format
//! rebuilds (`time` <f8, `type` |i1, `oid`/`size`/`price` <i8, `dir` |i1, `ob` <i8 [n, 40]).

use std::collections::HashMap;
use std::fs::File;
use std::io::Read;
use std::path::Path;

pub struct NpyArray {
    pub descr: String,
    pub shape: Vec<usize>,
    pub data: Vec<u8>,
}

impl NpyArray {
    fn elem(&self) -> usize {
        self.descr[2..].parse().unwrap_or(0)
    }
    pub fn len(&self) -> usize {
        self.shape.iter().product()
    }
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
    pub fn to_i64(&self) -> Result<Vec<i64>, String> {
        let n = self.len();
        match self.descr.as_str() {
            "<i8" => Ok(self.data.chunks_exact(8).take(n).map(|c| i64::from_le_bytes(c.try_into().unwrap())).collect()),
            "<i4" => Ok(self
                .data
                .chunks_exact(4)
                .take(n)
                .map(|c| i32::from_le_bytes(c.try_into().unwrap()) as i64)
                .collect()),
            "<i2" => Ok(self
                .data
                .chunks_exact(2)
                .take(n)
                .map(|c| i16::from_le_bytes(c.try_into().unwrap()) as i64)
                .collect()),
            "|i1" => Ok(self.data.iter().take(n).map(|&b| b as i8 as i64).collect()),
            "|u1" => Ok(self.data.iter().take(n).map(|&b| b as i64).collect()),
            d => Err(format!("unsupported integer dtype {d}")),
        }
    }
    pub fn to_f64(&self) -> Result<Vec<f64>, String> {
        if self.descr != "<f8" {
            return Err(format!("expected <f8, got {}", self.descr));
        }
        Ok(self.data.chunks_exact(8).take(self.len()).map(|c| f64::from_le_bytes(c.try_into().unwrap())).collect())
    }
}

fn header_field<'a>(h: &'a str, key: &str) -> Option<&'a str> {
    let i = h.find(&format!("'{key}':"))? + key.len() + 3;
    Some(h[i..].trim_start())
}

pub fn parse_npy(b: &[u8]) -> Result<NpyArray, String> {
    if b.len() < 10 || &b[..6] != b"\x93NUMPY" {
        return Err("not an .npy payload".into());
    }
    let (hlen, start) = match b[6] {
        1 => (u16::from_le_bytes([b[8], b[9]]) as usize, 10),
        2 | 3 => (u32::from_le_bytes([b[8], b[9], b[10], b[11]]) as usize, 12),
        v => return Err(format!("unsupported .npy version {v}")),
    };
    let h = std::str::from_utf8(&b[start..start + hlen]).map_err(|e| e.to_string())?;
    let d = header_field(h, "descr").ok_or("no descr")?;
    let descr = d[1..].split('\'').next().ok_or("bad descr")?.to_string();
    let fo = header_field(h, "fortran_order").ok_or("no fortran_order")?;
    if fo.starts_with("True") {
        return Err("fortran-ordered arrays are not supported".into());
    }
    let s = header_field(h, "shape").ok_or("no shape")?;
    let inner = &s[1..s.find(')').ok_or("bad shape")?];
    let shape: Vec<usize> = inner
        .split(',')
        .map(str::trim)
        .filter(|x| !x.is_empty())
        .map(|x| x.parse().map_err(|_| "bad dim"))
        .collect::<Result<_, _>>()?;
    let arr = NpyArray { descr, shape, data: b[start + hlen..].to_vec() };
    if !arr.descr.starts_with('<') && !arr.descr.starts_with('|') {
        return Err(format!("big-endian dtype {} not supported", arr.descr));
    }
    if arr.elem() > 0 && arr.data.len() < arr.len() * arr.elem() {
        return Err("truncated array data".into());
    }
    Ok(arr)
}

/// Read the listed members (without `.npy`) of an `.npz` archive.
pub fn read_npz(path: &Path, members: &[&str]) -> Result<HashMap<String, NpyArray>, String> {
    let f = File::open(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let mut z = zip::ZipArchive::new(f).map_err(|e| e.to_string())?;
    let mut out = HashMap::new();
    for m in members {
        let mut entry = z.by_name(&format!("{m}.npy")).map_err(|e| format!("{m}: {e}"))?;
        let mut buf = Vec::with_capacity(entry.size() as usize);
        entry.read_to_end(&mut buf).map_err(|e| e.to_string())?;
        out.insert(m.to_string(), parse_npy(&buf)?);
    }
    Ok(out)
}
