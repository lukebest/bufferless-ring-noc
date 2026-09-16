#pragma once
// Original ESL uses explicit find_or<T>(..., lvalue_default). toml11 3.7.1's
// conversion overload requires an rvalue for explicit T. Preserve its parsing,
// conversion and fallback semantics by copying the default in this outer shim.
#include_next <toml.hpp>
namespace toml {
template <class T>
inline T find_or(const value& source, const key& name, T& fallback) {
    return toml::find_or<T>(source, name, T(fallback));
}
}
