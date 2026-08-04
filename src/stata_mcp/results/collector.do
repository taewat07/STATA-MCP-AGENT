*! STATA-MCP structured result collector 1.0.0
version 17

mata:
string scalar _stata_mcp_json_string(string scalar value)
{
    string scalar slash, quote
    slash = char(92)
    quote = char(34)
    value = subinstr(value, slash, slash + slash)
    value = subinstr(value, quote, slash + quote)
    value = subinstr(value, char(10), slash + "n")
    value = subinstr(value, char(13), slash + "r")
    value = subinstr(value, char(9), slash + "t")
    return(quote + value + quote)
}

string scalar _stata_mcp_json_number(real scalar value)
{
    string scalar output
    if (missing(value)) return("null")
    output = strtrim(strofreal(value, "%24.17g"))
    if (substr(output, 1, 2) == "-.") output = "-0." + substr(output, 3, .)
    else if (substr(output, 1, 1) == ".") output = "0" + output
    return(output)
}

string scalar _stata_mcp_result_name(string scalar ns, string scalar name)
{
    if (ns == "global") return(name)
    return(ns + "(" + name + ")")
}

void _stata_mcp_emit_scalar(string scalar ns, string scalar name)
{
    string scalar q, line
    real scalar value
    q = char(34)
    value = st_numscalar(_stata_mcp_result_name(ns, name))
    line = "STATA_MCP_RESULT {" + q + "namespace" + q + ":" +
        _stata_mcp_json_string(ns) + "," + q + "name" + q + ":" +
        _stata_mcp_json_string(name) + "," + q + "type" + q + ":" +
        q + "scalar" + q + "," + q + "value" + q + ":" +
        _stata_mcp_json_number(value) + "}"
    printf("%s\n", line)
}

void _stata_mcp_emit_macro(string scalar ns, string scalar name)
{
    string scalar q, line, value
    q = char(34)
    value = st_global(_stata_mcp_result_name(ns, name))
    line = "STATA_MCP_RESULT {" + q + "namespace" + q + ":" +
        _stata_mcp_json_string(ns) + "," + q + "name" + q + ":" +
        _stata_mcp_json_string(name) + "," + q + "type" + q + ":" +
        q + "macro" + q + "," + q + "value" + q + ":" +
        _stata_mcp_json_string(value) + "}"
    printf("%s\n", line)
}

string scalar _stata_mcp_json_labels(string matrix stripe)
{
    real scalar index
    string scalar output
    output = "["
    for (index = 1; index <= rows(stripe); index++) {
        if (index > 1) output = output + ","
        output = output + _stata_mcp_json_string(stripe[index, 2])
    }
    return(output + "]")
}

void _stata_mcp_emit_matrix(string scalar ns, string scalar name)
{
    real matrix value
    real scalar row, column
    string scalar q, line, values
    string scalar fullname
    q = char(34)
    fullname = _stata_mcp_result_name(ns, name)
    value = st_matrix(fullname)
    values = "["
    for (row = 1; row <= rows(value); row++) {
        if (row > 1) values = values + ","
        values = values + "["
        for (column = 1; column <= cols(value); column++) {
            if (column > 1) values = values + ","
            values = values + _stata_mcp_json_number(value[row, column])
        }
        values = values + "]"
    }
    values = values + "]"
    line = "STATA_MCP_RESULT {" + q + "namespace" + q + ":" +
        _stata_mcp_json_string(ns) + "," + q + "name" + q + ":" +
        _stata_mcp_json_string(name) + "," + q + "type" + q + ":" +
        q + "matrix" + q + "," + q + "value" + q + ":" + values +
        "," + q + "row_names" + q + ":" +
        _stata_mcp_json_labels(st_matrixrowstripe(fullname)) + "," +
        q + "column_names" + q + ":" +
        _stata_mcp_json_labels(st_matrixcolstripe(fullname)) + "}"
    printf("%s\n", line)
}
end

capture program drop _stata_mcp_collect
program define _stata_mcp_collect
    version 17
    syntax, Namespace(string) Name(name) Type(string)
    if !inlist(`"`namespace'"', "r", "e", "s", "global") {
        display as error "unsupported STATA-MCP result namespace"
        exit 198
    }
    if `"`type'"' == "scalar" {
        mata: _stata_mcp_emit_scalar(st_local("namespace"), st_local("name"))
    }
    else if `"`type'"' == "macro" {
        mata: _stata_mcp_emit_macro(st_local("namespace"), st_local("name"))
    }
    else if `"`type'"' == "matrix" {
        mata: _stata_mcp_emit_matrix(st_local("namespace"), st_local("name"))
    }
    else {
        display as error "unsupported STATA-MCP result type"
        exit 198
    }
end
