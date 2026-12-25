/*! MoltenMetal/LineWaves adapted from React Bits, copyright 2026 David Haz. OGL 1.0.11, Unlicense. See cabinet-effects-LICENSE.txt. */
(()=>{function k(t){let e=t[0],r=t[1],i=t[2];return Math.sqrt(e*e+r*r+i*i)}function W(t,e){return t[0]=e[0],t[1]=e[1],t[2]=e[2],t}function xe(t,e,r,i){return t[0]=e,t[1]=r,t[2]=i,t}function $(t,e,r){return t[0]=e[0]+r[0],t[1]=e[1]+r[1],t[2]=e[2]+r[2],t}function K(t,e,r){return t[0]=e[0]-r[0],t[1]=e[1]-r[1],t[2]=e[2]-r[2],t}function me(t,e,r){return t[0]=e[0]*r[0],t[1]=e[1]*r[1],t[2]=e[2]*r[2],t}function ye(t,e,r){return t[0]=e[0]/r[0],t[1]=e[1]/r[1],t[2]=e[2]/r[2],t}function U(t,e,r){return t[0]=e[0]*r,t[1]=e[1]*r,t[2]=e[2]*r,t}function Me(t,e){let r=e[0]-t[0],i=e[1]-t[1],s=e[2]-t[2];return Math.sqrt(r*r+i*i+s*s)}function _e(t,e){let r=e[0]-t[0],i=e[1]-t[1],s=e[2]-t[2];return r*r+i*i+s*s}function J(t){let e=t[0],r=t[1],i=t[2];return e*e+r*r+i*i}function ve(t,e){return t[0]=-e[0],t[1]=-e[1],t[2]=-e[2],t}function Fe(t,e){return t[0]=1/e[0],t[1]=1/e[1],t[2]=1/e[2],t}function G(t,e){let r=e[0],i=e[1],s=e[2],l=r*r+i*i+s*s;return l>0&&(l=1/Math.sqrt(l)),t[0]=e[0]*l,t[1]=e[1]*l,t[2]=e[2]*l,t}function ee(t,e){return t[0]*e[0]+t[1]*e[1]+t[2]*e[2]}function te(t,e,r){let i=e[0],s=e[1],l=e[2],n=r[0],a=r[1],h=r[2];return t[0]=s*h-l*a,t[1]=l*n-i*h,t[2]=i*a-s*n,t}function we(t,e,r,i){let s=e[0],l=e[1],n=e[2];return t[0]=s+i*(r[0]-s),t[1]=l+i*(r[1]-l),t[2]=n+i*(r[2]-n),t}function Ee(t,e,r,i,s){let l=Math.exp(-i*s),n=e[0],a=e[1],h=e[2];return t[0]=r[0]+(n-r[0])*l,t[1]=r[1]+(a-r[1])*l,t[2]=r[2]+(h-r[2])*l,t}function Ce(t,e,r){let i=e[0],s=e[1],l=e[2],n=r[3]*i+r[7]*s+r[11]*l+r[15];return n=n||1,t[0]=(r[0]*i+r[4]*s+r[8]*l+r[12])/n,t[1]=(r[1]*i+r[5]*s+r[9]*l+r[13])/n,t[2]=(r[2]*i+r[6]*s+r[10]*l+r[14])/n,t}function be(t,e,r){let i=e[0],s=e[1],l=e[2],n=r[3]*i+r[7]*s+r[11]*l+r[15];return n=n||1,t[0]=(r[0]*i+r[4]*s+r[8]*l)/n,t[1]=(r[1]*i+r[5]*s+r[9]*l)/n,t[2]=(r[2]*i+r[6]*s+r[10]*l)/n,t}function Ae(t,e,r){let i=e[0],s=e[1],l=e[2];return t[0]=i*r[0]+s*r[3]+l*r[6],t[1]=i*r[1]+s*r[4]+l*r[7],t[2]=i*r[2]+s*r[5]+l*r[8],t}function Se(t,e,r){let i=e[0],s=e[1],l=e[2],n=r[0],a=r[1],h=r[2],o=r[3],c=a*l-h*s,f=h*i-n*l,u=n*s-a*i,d=a*u-h*f,p=h*c-n*u,g=n*f-a*c,x=o*2;return c*=x,f*=x,u*=x,d*=2,p*=2,g*=2,t[0]=i+c+d,t[1]=s+f+p,t[2]=l+u+g,t}var ze=(function(){let t=[0,0,0],e=[0,0,0];return function(r,i){W(t,r),W(e,i),G(t,t),G(e,e);let s=ee(t,e);return s>1?0:s<-1?Math.PI:Math.acos(s)}})();function Te(t,e){return t[0]===e[0]&&t[1]===e[1]&&t[2]===e[2]}var O=class t extends Array{constructor(e=0,r=e,i=e){return super(e,r,i),this}get x(){return this[0]}get y(){return this[1]}get z(){return this[2]}set x(e){this[0]=e}set y(e){this[1]=e}set z(e){this[2]=e}set(e,r=e,i=e){return e.length?this.copy(e):(xe(this,e,r,i),this)}copy(e){return W(this,e),this}add(e,r){return r?$(this,e,r):$(this,this,e),this}sub(e,r){return r?K(this,e,r):K(this,this,e),this}multiply(e){return e.length?me(this,this,e):U(this,this,e),this}divide(e){return e.length?ye(this,this,e):U(this,this,1/e),this}inverse(e=this){return Fe(this,e),this}len(){return k(this)}distance(e){return e?Me(this,e):k(this)}squaredLen(){return J(this)}squaredDistance(e){return e?_e(this,e):J(this)}negate(e=this){return ve(this,e),this}cross(e,r){return r?te(this,e,r):te(this,this,e),this}scale(e){return U(this,this,e),this}normalize(){return G(this,this),this}dot(e){return ee(this,e)}equals(e){return Te(this,e)}applyMatrix3(e){return Ae(this,this,e),this}applyMatrix4(e){return Ce(this,this,e),this}scaleRotateMatrix4(e){return be(this,this,e),this}applyQuaternion(e){return Se(this,this,e),this}angle(e){return ze(this,e)}lerp(e,r){return we(this,this,e,r),this}smoothLerp(e,r,i){return Ee(this,this,e,r,i),this}clone(){return new t(this[0],this[1],this[2])}fromArray(e,r=0){return this[0]=e[r],this[1]=e[r+1],this[2]=e[r+2],this}toArray(e=[],r=0){return e[r]=this[0],e[r+1]=this[1],e[r+2]=this[2],e}transformDirection(e){let r=this[0],i=this[1],s=this[2];return this[0]=e[0]*r+e[4]*i+e[8]*s,this[1]=e[1]*r+e[5]*i+e[9]*s,this[2]=e[2]*r+e[6]*i+e[10]*s,this.normalize()}};var Re=new O,Dt=1,Pt=1,Oe=!1,Q=class{constructor(e,r={}){e.canvas||console.error("gl not passed as first argument to Geometry"),this.gl=e,this.attributes=r,this.id=Dt++,this.VAOs={},this.drawRange={start:0,count:0},this.instancedCount=0,this.gl.renderer.bindVertexArray(null),this.gl.renderer.currentGeometry=null,this.glState=this.gl.renderer.state;for(let i in r)this.addAttribute(i,r[i])}addAttribute(e,r){if(this.attributes[e]=r,r.id=Pt++,r.size=r.size||1,r.type=r.type||(r.data.constructor===Float32Array?this.gl.FLOAT:r.data.constructor===Uint16Array?this.gl.UNSIGNED_SHORT:this.gl.UNSIGNED_INT),r.target=e==="index"?this.gl.ELEMENT_ARRAY_BUFFER:this.gl.ARRAY_BUFFER,r.normalized=r.normalized||!1,r.stride=r.stride||0,r.offset=r.offset||0,r.count=r.count||(r.stride?r.data.byteLength/r.stride:r.data.length/r.size),r.divisor=r.instanced||0,r.needsUpdate=!1,r.usage=r.usage||this.gl.STATIC_DRAW,r.buffer||this.updateAttribute(r),r.divisor){if(this.isInstanced=!0,this.instancedCount&&this.instancedCount!==r.count*r.divisor)return console.warn("geometry has multiple instanced buffers of different length"),this.instancedCount=Math.min(this.instancedCount,r.count*r.divisor);this.instancedCount=r.count*r.divisor}else e==="index"?this.drawRange.count=r.count:this.attributes.index||(this.drawRange.count=Math.max(this.drawRange.count,r.count))}updateAttribute(e){let r=!e.buffer;r&&(e.buffer=this.gl.createBuffer()),this.glState.boundBuffer!==e.buffer&&(this.gl.bindBuffer(e.target,e.buffer),this.glState.boundBuffer=e.buffer),r?this.gl.bufferData(e.target,e.data,e.usage):this.gl.bufferSubData(e.target,0,e.data),e.needsUpdate=!1}setIndex(e){this.addAttribute("index",e)}setDrawRange(e,r){this.drawRange.start=e,this.drawRange.count=r}setInstancedCount(e){this.instancedCount=e}createVAO(e){this.VAOs[e.attributeOrder]=this.gl.renderer.createVertexArray(),this.gl.renderer.bindVertexArray(this.VAOs[e.attributeOrder]),this.bindAttributes(e)}bindAttributes(e){e.attributeLocations.forEach((r,{name:i,type:s})=>{if(!this.attributes[i]){console.warn(`active attribute ${i} not being supplied`);return}let l=this.attributes[i];this.gl.bindBuffer(l.target,l.buffer),this.glState.boundBuffer=l.buffer;let n=1;s===35674&&(n=2),s===35675&&(n=3),s===35676&&(n=4);let a=l.size/n,h=n===1?0:n*n*4,o=n===1?0:n*4;for(let c=0;c<n;c++)this.gl.vertexAttribPointer(r+c,a,l.type,l.normalized,l.stride+h,l.offset+c*o),this.gl.enableVertexAttribArray(r+c),this.gl.renderer.vertexAttribDivisor(r+c,l.divisor)}),this.attributes.index&&this.gl.bindBuffer(this.gl.ELEMENT_ARRAY_BUFFER,this.attributes.index.buffer)}draw({program:e,mode:r=this.gl.TRIANGLES}){this.gl.renderer.currentGeometry!==`${this.id}_${e.attributeOrder}`&&(this.VAOs[e.attributeOrder]||this.createVAO(e),this.gl.renderer.bindVertexArray(this.VAOs[e.attributeOrder]),this.gl.renderer.currentGeometry=`${this.id}_${e.attributeOrder}`),e.attributeLocations.forEach((s,{name:l})=>{let n=this.attributes[l];n.needsUpdate&&this.updateAttribute(n)});let i=2;this.attributes.index?.type===this.gl.UNSIGNED_INT&&(i=4),this.isInstanced?this.attributes.index?this.gl.renderer.drawElementsInstanced(r,this.drawRange.count,this.attributes.index.type,this.attributes.index.offset+this.drawRange.start*i,this.instancedCount):this.gl.renderer.drawArraysInstanced(r,this.drawRange.start,this.drawRange.count,this.instancedCount):this.attributes.index?this.gl.drawElements(r,this.drawRange.count,this.attributes.index.type,this.attributes.index.offset+this.drawRange.start*i):this.gl.drawArrays(r,this.drawRange.start,this.drawRange.count)}getPosition(){let e=this.attributes.position;if(e.data)return e;if(!Oe)return console.warn("No position buffer data found to compute bounds"),Oe=!0}computeBoundingBox(e){e||(e=this.getPosition());let r=e.data,i=e.size;this.bounds||(this.bounds={min:new O,max:new O,center:new O,scale:new O,radius:1/0});let s=this.bounds.min,l=this.bounds.max,n=this.bounds.center,a=this.bounds.scale;s.set(1/0),l.set(-1/0);for(let h=0,o=r.length;h<o;h+=i){let c=r[h],f=r[h+1],u=r[h+2];s.x=Math.min(c,s.x),s.y=Math.min(f,s.y),s.z=Math.min(u,s.z),l.x=Math.max(c,l.x),l.y=Math.max(f,l.y),l.z=Math.max(u,l.z)}a.sub(l,s),n.add(s,l).divide(2)}computeBoundingSphere(e){e||(e=this.getPosition());let r=e.data,i=e.size;this.bounds||this.computeBoundingBox(e);let s=0;for(let l=0,n=r.length;l<n;l+=i)Re.fromArray(r,l),s=Math.max(s,this.bounds.center.squaredDistance(Re));this.bounds.radius=Math.sqrt(s)}remove(){for(let e in this.VAOs)this.gl.renderer.deleteVertexArray(this.VAOs[e]),delete this.VAOs[e];for(let e in this.attributes)this.gl.deleteBuffer(this.attributes[e].buffer),delete this.attributes[e]}};var Nt=1,Be={},D=class{constructor(e,{vertex:r,fragment:i,uniforms:s={},transparent:l=!1,cullFace:n=e.BACK,frontFace:a=e.CCW,depthTest:h=!0,depthWrite:o=!0,depthFunc:c=e.LEQUAL}={}){e.canvas||console.error("gl not passed as first argument to Program"),this.gl=e,this.uniforms=s,this.id=Nt++,r||console.warn("vertex shader not supplied"),i||console.warn("fragment shader not supplied"),this.transparent=l,this.cullFace=n,this.frontFace=a,this.depthTest=h,this.depthWrite=o,this.depthFunc=c,this.blendFunc={},this.blendEquation={},this.stencilFunc={},this.stencilOp={},this.transparent&&!this.blendFunc.src&&(this.gl.renderer.premultipliedAlpha?this.setBlendFunc(this.gl.ONE,this.gl.ONE_MINUS_SRC_ALPHA):this.setBlendFunc(this.gl.SRC_ALPHA,this.gl.ONE_MINUS_SRC_ALPHA)),this.vertexShader=e.createShader(e.VERTEX_SHADER),this.fragmentShader=e.createShader(e.FRAGMENT_SHADER),this.program=e.createProgram(),e.attachShader(this.program,this.vertexShader),e.attachShader(this.program,this.fragmentShader),this.setShaders({vertex:r,fragment:i})}setShaders({vertex:e,fragment:r}){if(e&&(this.gl.shaderSource(this.vertexShader,e),this.gl.compileShader(this.vertexShader),this.gl.getShaderInfoLog(this.vertexShader)!==""&&console.warn(`${this.gl.getShaderInfoLog(this.vertexShader)}
Vertex Shader
${Ie(e)}`)),r&&(this.gl.shaderSource(this.fragmentShader,r),this.gl.compileShader(this.fragmentShader),this.gl.getShaderInfoLog(this.fragmentShader)!==""&&console.warn(`${this.gl.getShaderInfoLog(this.fragmentShader)}
Fragment Shader
${Ie(r)}`)),this.gl.linkProgram(this.program),!this.gl.getProgramParameter(this.program,this.gl.LINK_STATUS))return console.warn(this.gl.getProgramInfoLog(this.program));this.uniformLocations=new Map;let i=this.gl.getProgramParameter(this.program,this.gl.ACTIVE_UNIFORMS);for(let n=0;n<i;n++){let a=this.gl.getActiveUniform(this.program,n);this.uniformLocations.set(a,this.gl.getUniformLocation(this.program,a.name));let h=a.name.match(/(\w+)/g);a.uniformName=h[0],a.nameComponents=h.slice(1)}this.attributeLocations=new Map;let s=[],l=this.gl.getProgramParameter(this.program,this.gl.ACTIVE_ATTRIBUTES);for(let n=0;n<l;n++){let a=this.gl.getActiveAttrib(this.program,n),h=this.gl.getAttribLocation(this.program,a.name);h!==-1&&(s[h]=a.name,this.attributeLocations.set(a,h))}this.attributeOrder=s.join("")}setBlendFunc(e,r,i,s){this.blendFunc.src=e,this.blendFunc.dst=r,this.blendFunc.srcAlpha=i,this.blendFunc.dstAlpha=s,e&&(this.transparent=!0)}setBlendEquation(e,r){this.blendEquation.modeRGB=e,this.blendEquation.modeAlpha=r}setStencilFunc(e,r,i){this.stencilRef=r,this.stencilFunc.func=e,this.stencilFunc.ref=r,this.stencilFunc.mask=i}setStencilOp(e,r,i){this.stencilOp.stencilFail=e,this.stencilOp.depthFail=r,this.stencilOp.depthPass=i}applyState(){this.depthTest?this.gl.renderer.enable(this.gl.DEPTH_TEST):this.gl.renderer.disable(this.gl.DEPTH_TEST),this.cullFace?this.gl.renderer.enable(this.gl.CULL_FACE):this.gl.renderer.disable(this.gl.CULL_FACE),this.blendFunc.src?this.gl.renderer.enable(this.gl.BLEND):this.gl.renderer.disable(this.gl.BLEND),this.cullFace&&this.gl.renderer.setCullFace(this.cullFace),this.gl.renderer.setFrontFace(this.frontFace),this.gl.renderer.setDepthMask(this.depthWrite),this.gl.renderer.setDepthFunc(this.depthFunc),this.blendFunc.src&&this.gl.renderer.setBlendFunc(this.blendFunc.src,this.blendFunc.dst,this.blendFunc.srcAlpha,this.blendFunc.dstAlpha),this.gl.renderer.setBlendEquation(this.blendEquation.modeRGB,this.blendEquation.modeAlpha),this.stencilFunc.func||this.stencilOp.stencilFail?this.gl.renderer.enable(this.gl.STENCIL_TEST):this.gl.renderer.disable(this.gl.STENCIL_TEST),this.gl.renderer.setStencilFunc(this.stencilFunc.func,this.stencilFunc.ref,this.stencilFunc.mask),this.gl.renderer.setStencilOp(this.stencilOp.stencilFail,this.stencilOp.depthFail,this.stencilOp.depthPass)}use({flipFaces:e=!1}={}){let r=-1;this.gl.renderer.state.currentProgram===this.id||(this.gl.useProgram(this.program),this.gl.renderer.state.currentProgram=this.id),this.uniformLocations.forEach((s,l)=>{let n=this.uniforms[l.uniformName];for(let a of l.nameComponents){if(!n)break;if(a in n)n=n[a];else{if(Array.isArray(n.value))break;n=void 0;break}}if(!n)return Ve(`Active uniform ${l.name} has not been supplied`);if(n&&n.value===void 0)return Ve(`${l.name} uniform is missing a value parameter`);if(n.value.texture)return r=r+1,n.value.update(r),re(this.gl,l.type,s,r);if(n.value.length&&n.value[0].texture){let a=[];return n.value.forEach(h=>{r=r+1,h.update(r),a.push(r)}),re(this.gl,l.type,s,a)}re(this.gl,l.type,s,n.value)}),this.applyState(),e&&this.gl.renderer.setFrontFace(this.frontFace===this.gl.CCW?this.gl.CW:this.gl.CCW)}remove(){this.gl.deleteProgram(this.program)}};function re(t,e,r,i){i=i.length?qt(i):i;let s=t.renderer.state.uniformLocations.get(r);if(i.length)if(s===void 0||s.length!==i.length)t.renderer.state.uniformLocations.set(r,i.slice(0));else{if(Wt(s,i))return;s.set?s.set(i):Gt(s,i),t.renderer.state.uniformLocations.set(r,s)}else{if(s===i)return;t.renderer.state.uniformLocations.set(r,i)}switch(e){case 5126:return i.length?t.uniform1fv(r,i):t.uniform1f(r,i);case 35664:return t.uniform2fv(r,i);case 35665:return t.uniform3fv(r,i);case 35666:return t.uniform4fv(r,i);case 35670:case 5124:case 35678:case 36306:case 35680:case 36289:return i.length?t.uniform1iv(r,i):t.uniform1i(r,i);case 35671:case 35667:return t.uniform2iv(r,i);case 35672:case 35668:return t.uniform3iv(r,i);case 35673:case 35669:return t.uniform4iv(r,i);case 35674:return t.uniformMatrix2fv(r,!1,i);case 35675:return t.uniformMatrix3fv(r,!1,i);case 35676:return t.uniformMatrix4fv(r,!1,i)}}function Ie(t){let e=t.split(`
`);for(let r=0;r<e.length;r++)e[r]=r+1+": "+e[r];return e.join(`
`)}function qt(t){let e=t.length,r=t[0].length;if(r===void 0)return t;let i=e*r,s=Be[i];s||(Be[i]=s=new Float32Array(i));for(let l=0;l<e;l++)s.set(t[l],l*r);return s}function Wt(t,e){if(t.length!==e.length)return!1;for(let r=0,i=t.length;r<i;r++)if(t[r]!==e[r])return!1;return!0}function Gt(t,e){for(let r=0,i=t.length;r<i;r++)t[r]=e[r]}var ie=0;function Ve(t){ie>100||(console.warn(t),ie++,ie>100&&console.warn("More than 100 program warnings - stopping logs."))}var se=new O,Ut=1,P=class{constructor({canvas:e=document.createElement("canvas"),width:r=300,height:i=150,dpr:s=1,alpha:l=!1,depth:n=!0,stencil:a=!1,antialias:h=!1,premultipliedAlpha:o=!1,preserveDrawingBuffer:c=!1,powerPreference:f="default",autoClear:u=!0,webgl:d=2}={}){let p={alpha:l,depth:n,stencil:a,antialias:h,premultipliedAlpha:o,preserveDrawingBuffer:c,powerPreference:f};this.dpr=s,this.alpha=l,this.color=!0,this.depth=n,this.stencil=a,this.premultipliedAlpha=o,this.autoClear=u,this.id=Ut++,d===2&&(this.gl=e.getContext("webgl2",p)),this.isWebgl2=!!this.gl,this.gl||(this.gl=e.getContext("webgl",p)),this.gl||console.error("unable to create webgl context"),this.gl.renderer=this,this.setSize(r,i),this.state={},this.state.blendFunc={src:this.gl.ONE,dst:this.gl.ZERO},this.state.blendEquation={modeRGB:this.gl.FUNC_ADD},this.state.cullFace=!1,this.state.frontFace=this.gl.CCW,this.state.depthMask=!0,this.state.depthFunc=this.gl.LEQUAL,this.state.premultiplyAlpha=!1,this.state.flipY=!1,this.state.unpackAlignment=4,this.state.framebuffer=null,this.state.viewport={x:0,y:0,width:null,height:null},this.state.textureUnits=[],this.state.activeTextureUnit=0,this.state.boundBuffer=null,this.state.uniformLocations=new Map,this.state.currentProgram=null,this.extensions={},this.isWebgl2?(this.getExtension("EXT_color_buffer_float"),this.getExtension("OES_texture_float_linear")):(this.getExtension("OES_texture_float"),this.getExtension("OES_texture_float_linear"),this.getExtension("OES_texture_half_float"),this.getExtension("OES_texture_half_float_linear"),this.getExtension("OES_element_index_uint"),this.getExtension("OES_standard_derivatives"),this.getExtension("EXT_sRGB"),this.getExtension("WEBGL_depth_texture"),this.getExtension("WEBGL_draw_buffers")),this.getExtension("WEBGL_compressed_texture_astc"),this.getExtension("EXT_texture_compression_bptc"),this.getExtension("WEBGL_compressed_texture_s3tc"),this.getExtension("WEBGL_compressed_texture_etc1"),this.getExtension("WEBGL_compressed_texture_pvrtc"),this.getExtension("WEBKIT_WEBGL_compressed_texture_pvrtc"),this.vertexAttribDivisor=this.getExtension("ANGLE_instanced_arrays","vertexAttribDivisor","vertexAttribDivisorANGLE"),this.drawArraysInstanced=this.getExtension("ANGLE_instanced_arrays","drawArraysInstanced","drawArraysInstancedANGLE"),this.drawElementsInstanced=this.getExtension("ANGLE_instanced_arrays","drawElementsInstanced","drawElementsInstancedANGLE"),this.createVertexArray=this.getExtension("OES_vertex_array_object","createVertexArray","createVertexArrayOES"),this.bindVertexArray=this.getExtension("OES_vertex_array_object","bindVertexArray","bindVertexArrayOES"),this.deleteVertexArray=this.getExtension("OES_vertex_array_object","deleteVertexArray","deleteVertexArrayOES"),this.drawBuffers=this.getExtension("WEBGL_draw_buffers","drawBuffers","drawBuffersWEBGL"),this.parameters={},this.parameters.maxTextureUnits=this.gl.getParameter(this.gl.MAX_COMBINED_TEXTURE_IMAGE_UNITS),this.parameters.maxAnisotropy=this.getExtension("EXT_texture_filter_anisotropic")?this.gl.getParameter(this.getExtension("EXT_texture_filter_anisotropic").MAX_TEXTURE_MAX_ANISOTROPY_EXT):0}setSize(e,r){this.width=e,this.height=r,this.gl.canvas.width=e*this.dpr,this.gl.canvas.height=r*this.dpr,this.gl.canvas.style&&Object.assign(this.gl.canvas.style,{width:e+"px",height:r+"px"})}setViewport(e,r,i=0,s=0){this.state.viewport.width===e&&this.state.viewport.height===r||(this.state.viewport.width=e,this.state.viewport.height=r,this.state.viewport.x=i,this.state.viewport.y=s,this.gl.viewport(i,s,e,r))}setScissor(e,r,i=0,s=0){this.gl.scissor(i,s,e,r)}enable(e){this.state[e]!==!0&&(this.gl.enable(e),this.state[e]=!0)}disable(e){this.state[e]!==!1&&(this.gl.disable(e),this.state[e]=!1)}setBlendFunc(e,r,i,s){this.state.blendFunc.src===e&&this.state.blendFunc.dst===r&&this.state.blendFunc.srcAlpha===i&&this.state.blendFunc.dstAlpha===s||(this.state.blendFunc.src=e,this.state.blendFunc.dst=r,this.state.blendFunc.srcAlpha=i,this.state.blendFunc.dstAlpha=s,i!==void 0?this.gl.blendFuncSeparate(e,r,i,s):this.gl.blendFunc(e,r))}setBlendEquation(e,r){e=e||this.gl.FUNC_ADD,!(this.state.blendEquation.modeRGB===e&&this.state.blendEquation.modeAlpha===r)&&(this.state.blendEquation.modeRGB=e,this.state.blendEquation.modeAlpha=r,r!==void 0?this.gl.blendEquationSeparate(e,r):this.gl.blendEquation(e))}setCullFace(e){this.state.cullFace!==e&&(this.state.cullFace=e,this.gl.cullFace(e))}setFrontFace(e){this.state.frontFace!==e&&(this.state.frontFace=e,this.gl.frontFace(e))}setDepthMask(e){this.state.depthMask!==e&&(this.state.depthMask=e,this.gl.depthMask(e))}setDepthFunc(e){this.state.depthFunc!==e&&(this.state.depthFunc=e,this.gl.depthFunc(e))}setStencilMask(e){this.state.stencilMask!==e&&(this.state.stencilMask=e,this.gl.stencilMask(e))}setStencilFunc(e,r,i){this.state.stencilFunc===e&&this.state.stencilRef===r&&this.state.stencilFuncMask===i||(this.state.stencilFunc=e||this.gl.ALWAYS,this.state.stencilRef=r||0,this.state.stencilFuncMask=i||0,this.gl.stencilFunc(e||this.gl.ALWAYS,r||0,i||0))}setStencilOp(e,r,i){this.state.stencilFail===e&&this.state.stencilDepthFail===r&&this.state.stencilDepthPass===i||(this.state.stencilFail=e,this.state.stencilDepthFail=r,this.state.stencilDepthPass=i,this.gl.stencilOp(e,r,i))}activeTexture(e){this.state.activeTextureUnit!==e&&(this.state.activeTextureUnit=e,this.gl.activeTexture(this.gl.TEXTURE0+e))}bindFramebuffer({target:e=this.gl.FRAMEBUFFER,buffer:r=null}={}){this.state.framebuffer!==r&&(this.state.framebuffer=r,this.gl.bindFramebuffer(e,r))}getExtension(e,r,i){return r&&this.gl[r]?this.gl[r].bind(this.gl):(this.extensions[e]||(this.extensions[e]=this.gl.getExtension(e)),r?this.extensions[e]?this.extensions[e][i].bind(this.extensions[e]):null:this.extensions[e])}sortOpaque(e,r){return e.renderOrder!==r.renderOrder?e.renderOrder-r.renderOrder:e.program.id!==r.program.id?e.program.id-r.program.id:e.zDepth!==r.zDepth?e.zDepth-r.zDepth:r.id-e.id}sortTransparent(e,r){return e.renderOrder!==r.renderOrder?e.renderOrder-r.renderOrder:e.zDepth!==r.zDepth?r.zDepth-e.zDepth:r.id-e.id}sortUI(e,r){return e.renderOrder!==r.renderOrder?e.renderOrder-r.renderOrder:e.program.id!==r.program.id?e.program.id-r.program.id:r.id-e.id}getRenderList({scene:e,camera:r,frustumCull:i,sort:s}){let l=[];if(r&&i&&r.updateFrustum(),e.traverse(n=>{if(!n.visible)return!0;n.draw&&(i&&n.frustumCulled&&r&&!r.frustumIntersectsMesh(n)||l.push(n))}),s){let n=[],a=[],h=[];l.forEach(o=>{o.program.transparent?o.program.depthTest?a.push(o):h.push(o):n.push(o),o.zDepth=0,!(o.renderOrder!==0||!o.program.depthTest||!r)&&(o.worldMatrix.getTranslation(se),se.applyMatrix4(r.projectionViewMatrix),o.zDepth=se.z)}),n.sort(this.sortOpaque),a.sort(this.sortTransparent),h.sort(this.sortUI),l=n.concat(a,h)}return l}render({scene:e,camera:r,target:i=null,update:s=!0,sort:l=!0,frustumCull:n=!0,clear:a}){i===null?(this.bindFramebuffer(),this.setViewport(this.width*this.dpr,this.height*this.dpr)):(this.bindFramebuffer(i),this.setViewport(i.width,i.height)),(a||this.autoClear&&a!==!1)&&(this.depth&&(!i||i.depth)&&(this.enable(this.gl.DEPTH_TEST),this.setDepthMask(!0)),(this.stencil||!i||i.stencil)&&(this.enable(this.gl.STENCIL_TEST),this.setStencilMask(255)),this.gl.clear((this.color?this.gl.COLOR_BUFFER_BIT:0)|(this.depth?this.gl.DEPTH_BUFFER_BIT:0)|(this.stencil?this.gl.STENCIL_BUFFER_BIT:0))),s&&e.updateMatrixWorld(),r&&r.updateMatrixWorld(),this.getRenderList({scene:e,camera:r,frustumCull:n,sort:l}).forEach(o=>{o.draw({camera:r})})}};function ke(t,e){return t[0]=e[0],t[1]=e[1],t[2]=e[2],t[3]=e[3],t}function De(t,e,r,i,s){return t[0]=e,t[1]=r,t[2]=i,t[3]=s,t}function Pe(t,e){let r=e[0],i=e[1],s=e[2],l=e[3],n=r*r+i*i+s*s+l*l;return n>0&&(n=1/Math.sqrt(n)),t[0]=r*n,t[1]=i*n,t[2]=s*n,t[3]=l*n,t}function Ne(t,e){return t[0]*e[0]+t[1]*e[1]+t[2]*e[2]+t[3]*e[3]}function qe(t){return t[0]=0,t[1]=0,t[2]=0,t[3]=1,t}function We(t,e,r){r=r*.5;let i=Math.sin(r);return t[0]=i*e[0],t[1]=i*e[1],t[2]=i*e[2],t[3]=Math.cos(r),t}function ne(t,e,r){let i=e[0],s=e[1],l=e[2],n=e[3],a=r[0],h=r[1],o=r[2],c=r[3];return t[0]=i*c+n*a+s*o-l*h,t[1]=s*c+n*h+l*a-i*o,t[2]=l*c+n*o+i*h-s*a,t[3]=n*c-i*a-s*h-l*o,t}function Ge(t,e,r){r*=.5;let i=e[0],s=e[1],l=e[2],n=e[3],a=Math.sin(r),h=Math.cos(r);return t[0]=i*h+n*a,t[1]=s*h+l*a,t[2]=l*h-s*a,t[3]=n*h-i*a,t}function Ue(t,e,r){r*=.5;let i=e[0],s=e[1],l=e[2],n=e[3],a=Math.sin(r),h=Math.cos(r);return t[0]=i*h-l*a,t[1]=s*h+n*a,t[2]=l*h+i*a,t[3]=n*h-s*a,t}function Qe(t,e,r){r*=.5;let i=e[0],s=e[1],l=e[2],n=e[3],a=Math.sin(r),h=Math.cos(r);return t[0]=i*h+s*a,t[1]=s*h-i*a,t[2]=l*h+n*a,t[3]=n*h-l*a,t}function Xe(t,e,r,i){let s=e[0],l=e[1],n=e[2],a=e[3],h=r[0],o=r[1],c=r[2],f=r[3],u,d,p,g,x;return d=s*h+l*o+n*c+a*f,d<0&&(d=-d,h=-h,o=-o,c=-c,f=-f),1-d>1e-6?(u=Math.acos(d),p=Math.sin(u),g=Math.sin((1-i)*u)/p,x=Math.sin(i*u)/p):(g=1-i,x=i),t[0]=g*s+x*h,t[1]=g*l+x*o,t[2]=g*n+x*c,t[3]=g*a+x*f,t}function Ye(t,e){let r=e[0],i=e[1],s=e[2],l=e[3],n=r*r+i*i+s*s+l*l,a=n?1/n:0;return t[0]=-r*a,t[1]=-i*a,t[2]=-s*a,t[3]=l*a,t}function Ze(t,e){return t[0]=-e[0],t[1]=-e[1],t[2]=-e[2],t[3]=e[3],t}function He(t,e){let r=e[0]+e[4]+e[8],i;if(r>0)i=Math.sqrt(r+1),t[3]=.5*i,i=.5/i,t[0]=(e[5]-e[7])*i,t[1]=(e[6]-e[2])*i,t[2]=(e[1]-e[3])*i;else{let s=0;e[4]>e[0]&&(s=1),e[8]>e[s*3+s]&&(s=2);let l=(s+1)%3,n=(s+2)%3;i=Math.sqrt(e[s*3+s]-e[l*3+l]-e[n*3+n]+1),t[s]=.5*i,i=.5/i,t[3]=(e[l*3+n]-e[n*3+l])*i,t[l]=(e[l*3+s]+e[s*3+l])*i,t[n]=(e[n*3+s]+e[s*3+n])*i}return t}function je(t,e,r="YXZ"){let i=Math.sin(e[0]*.5),s=Math.cos(e[0]*.5),l=Math.sin(e[1]*.5),n=Math.cos(e[1]*.5),a=Math.sin(e[2]*.5),h=Math.cos(e[2]*.5);return r==="XYZ"?(t[0]=i*n*h+s*l*a,t[1]=s*l*h-i*n*a,t[2]=s*n*a+i*l*h,t[3]=s*n*h-i*l*a):r==="YXZ"?(t[0]=i*n*h+s*l*a,t[1]=s*l*h-i*n*a,t[2]=s*n*a-i*l*h,t[3]=s*n*h+i*l*a):r==="ZXY"?(t[0]=i*n*h-s*l*a,t[1]=s*l*h+i*n*a,t[2]=s*n*a+i*l*h,t[3]=s*n*h-i*l*a):r==="ZYX"?(t[0]=i*n*h-s*l*a,t[1]=s*l*h+i*n*a,t[2]=s*n*a-i*l*h,t[3]=s*n*h+i*l*a):r==="YZX"?(t[0]=i*n*h+s*l*a,t[1]=s*l*h+i*n*a,t[2]=s*n*a-i*l*h,t[3]=s*n*h-i*l*a):r==="XZY"&&(t[0]=i*n*h-s*l*a,t[1]=s*l*h-i*n*a,t[2]=s*n*a+i*l*h,t[3]=s*n*h+i*l*a),t}var $e=ke,Ke=De;var Je=Ne;var et=Pe;var X=class extends Array{constructor(e=0,r=0,i=0,s=1){super(e,r,i,s),this.onChange=()=>{},this._target=this;let l=["0","1","2","3"];return new Proxy(this,{set(n,a){let h=Reflect.set(...arguments);return h&&l.includes(a)&&n.onChange(),h}})}get x(){return this[0]}get y(){return this[1]}get z(){return this[2]}get w(){return this[3]}set x(e){this._target[0]=e,this.onChange()}set y(e){this._target[1]=e,this.onChange()}set z(e){this._target[2]=e,this.onChange()}set w(e){this._target[3]=e,this.onChange()}identity(){return qe(this._target),this.onChange(),this}set(e,r,i,s){return e.length?this.copy(e):(Ke(this._target,e,r,i,s),this.onChange(),this)}rotateX(e){return Ge(this._target,this._target,e),this.onChange(),this}rotateY(e){return Ue(this._target,this._target,e),this.onChange(),this}rotateZ(e){return Qe(this._target,this._target,e),this.onChange(),this}inverse(e=this._target){return Ye(this._target,e),this.onChange(),this}conjugate(e=this._target){return Ze(this._target,e),this.onChange(),this}copy(e){return $e(this._target,e),this.onChange(),this}normalize(e=this._target){return et(this._target,e),this.onChange(),this}multiply(e,r){return r?ne(this._target,e,r):ne(this._target,this._target,e),this.onChange(),this}dot(e){return Je(this._target,e)}fromMatrix3(e){return He(this._target,e),this.onChange(),this}fromEuler(e,r){return je(this._target,e,e.order),r||this.onChange(),this}fromAxisAngle(e,r){return We(this._target,e,r),this.onChange(),this}slerp(e,r){return Xe(this._target,this._target,e,r),this.onChange(),this}fromArray(e,r=0){return this._target[0]=e[r],this._target[1]=e[r+1],this._target[2]=e[r+2],this._target[3]=e[r+3],this.onChange(),this}toArray(e=[],r=0){return e[r]=this[0],e[r+1]=this[1],e[r+2]=this[2],e[r+3]=this[3],e}};var Yt=1e-6;function tt(t,e){return t[0]=e[0],t[1]=e[1],t[2]=e[2],t[3]=e[3],t[4]=e[4],t[5]=e[5],t[6]=e[6],t[7]=e[7],t[8]=e[8],t[9]=e[9],t[10]=e[10],t[11]=e[11],t[12]=e[12],t[13]=e[13],t[14]=e[14],t[15]=e[15],t}function rt(t,e,r,i,s,l,n,a,h,o,c,f,u,d,p,g,x){return t[0]=e,t[1]=r,t[2]=i,t[3]=s,t[4]=l,t[5]=n,t[6]=a,t[7]=h,t[8]=o,t[9]=c,t[10]=f,t[11]=u,t[12]=d,t[13]=p,t[14]=g,t[15]=x,t}function it(t){return t[0]=1,t[1]=0,t[2]=0,t[3]=0,t[4]=0,t[5]=1,t[6]=0,t[7]=0,t[8]=0,t[9]=0,t[10]=1,t[11]=0,t[12]=0,t[13]=0,t[14]=0,t[15]=1,t}function st(t,e){let r=e[0],i=e[1],s=e[2],l=e[3],n=e[4],a=e[5],h=e[6],o=e[7],c=e[8],f=e[9],u=e[10],d=e[11],p=e[12],g=e[13],x=e[14],m=e[15],E=r*a-i*n,M=r*h-s*n,_=r*o-l*n,F=i*h-s*a,v=i*o-l*a,C=s*o-l*h,L=c*g-f*p,S=c*x-u*p,b=c*m-d*p,z=f*x-u*g,A=f*m-d*g,T=u*m-d*x,w=E*T-M*A+_*z+F*b-v*S+C*L;return w?(w=1/w,t[0]=(a*T-h*A+o*z)*w,t[1]=(s*A-i*T-l*z)*w,t[2]=(g*C-x*v+m*F)*w,t[3]=(u*v-f*C-d*F)*w,t[4]=(h*b-n*T-o*S)*w,t[5]=(r*T-s*b+l*S)*w,t[6]=(x*_-p*C-m*M)*w,t[7]=(c*C-u*_+d*M)*w,t[8]=(n*A-a*b+o*L)*w,t[9]=(i*b-r*A-l*L)*w,t[10]=(p*v-g*_+m*E)*w,t[11]=(f*_-c*v-d*E)*w,t[12]=(a*S-n*z-h*L)*w,t[13]=(r*z-i*S+s*L)*w,t[14]=(g*M-p*F-x*E)*w,t[15]=(c*F-f*M+u*E)*w,t):null}function le(t){let e=t[0],r=t[1],i=t[2],s=t[3],l=t[4],n=t[5],a=t[6],h=t[7],o=t[8],c=t[9],f=t[10],u=t[11],d=t[12],p=t[13],g=t[14],x=t[15],m=e*n-r*l,E=e*a-i*l,M=e*h-s*l,_=r*a-i*n,F=r*h-s*n,v=i*h-s*a,C=o*p-c*d,L=o*g-f*d,S=o*x-u*d,b=c*g-f*p,z=c*x-u*p,A=f*x-u*g;return m*A-E*z+M*b+_*S-F*L+v*C}function ae(t,e,r){let i=e[0],s=e[1],l=e[2],n=e[3],a=e[4],h=e[5],o=e[6],c=e[7],f=e[8],u=e[9],d=e[10],p=e[11],g=e[12],x=e[13],m=e[14],E=e[15],M=r[0],_=r[1],F=r[2],v=r[3];return t[0]=M*i+_*a+F*f+v*g,t[1]=M*s+_*h+F*u+v*x,t[2]=M*l+_*o+F*d+v*m,t[3]=M*n+_*c+F*p+v*E,M=r[4],_=r[5],F=r[6],v=r[7],t[4]=M*i+_*a+F*f+v*g,t[5]=M*s+_*h+F*u+v*x,t[6]=M*l+_*o+F*d+v*m,t[7]=M*n+_*c+F*p+v*E,M=r[8],_=r[9],F=r[10],v=r[11],t[8]=M*i+_*a+F*f+v*g,t[9]=M*s+_*h+F*u+v*x,t[10]=M*l+_*o+F*d+v*m,t[11]=M*n+_*c+F*p+v*E,M=r[12],_=r[13],F=r[14],v=r[15],t[12]=M*i+_*a+F*f+v*g,t[13]=M*s+_*h+F*u+v*x,t[14]=M*l+_*o+F*d+v*m,t[15]=M*n+_*c+F*p+v*E,t}function nt(t,e,r){let i=r[0],s=r[1],l=r[2],n,a,h,o,c,f,u,d,p,g,x,m;return e===t?(t[12]=e[0]*i+e[4]*s+e[8]*l+e[12],t[13]=e[1]*i+e[5]*s+e[9]*l+e[13],t[14]=e[2]*i+e[6]*s+e[10]*l+e[14],t[15]=e[3]*i+e[7]*s+e[11]*l+e[15]):(n=e[0],a=e[1],h=e[2],o=e[3],c=e[4],f=e[5],u=e[6],d=e[7],p=e[8],g=e[9],x=e[10],m=e[11],t[0]=n,t[1]=a,t[2]=h,t[3]=o,t[4]=c,t[5]=f,t[6]=u,t[7]=d,t[8]=p,t[9]=g,t[10]=x,t[11]=m,t[12]=n*i+c*s+p*l+e[12],t[13]=a*i+f*s+g*l+e[13],t[14]=h*i+u*s+x*l+e[14],t[15]=o*i+d*s+m*l+e[15]),t}function lt(t,e,r){let i=r[0],s=r[1],l=r[2];return t[0]=e[0]*i,t[1]=e[1]*i,t[2]=e[2]*i,t[3]=e[3]*i,t[4]=e[4]*s,t[5]=e[5]*s,t[6]=e[6]*s,t[7]=e[7]*s,t[8]=e[8]*l,t[9]=e[9]*l,t[10]=e[10]*l,t[11]=e[11]*l,t[12]=e[12],t[13]=e[13],t[14]=e[14],t[15]=e[15],t}function at(t,e,r,i){let s=i[0],l=i[1],n=i[2],a=Math.hypot(s,l,n),h,o,c,f,u,d,p,g,x,m,E,M,_,F,v,C,L,S,b,z,A,T,w,R;return Math.abs(a)<Yt?null:(a=1/a,s*=a,l*=a,n*=a,h=Math.sin(r),o=Math.cos(r),c=1-o,f=e[0],u=e[1],d=e[2],p=e[3],g=e[4],x=e[5],m=e[6],E=e[7],M=e[8],_=e[9],F=e[10],v=e[11],C=s*s*c+o,L=l*s*c+n*h,S=n*s*c-l*h,b=s*l*c-n*h,z=l*l*c+o,A=n*l*c+s*h,T=s*n*c+l*h,w=l*n*c-s*h,R=n*n*c+o,t[0]=f*C+g*L+M*S,t[1]=u*C+x*L+_*S,t[2]=d*C+m*L+F*S,t[3]=p*C+E*L+v*S,t[4]=f*b+g*z+M*A,t[5]=u*b+x*z+_*A,t[6]=d*b+m*z+F*A,t[7]=p*b+E*z+v*A,t[8]=f*T+g*w+M*R,t[9]=u*T+x*w+_*R,t[10]=d*T+m*w+F*R,t[11]=p*T+E*w+v*R,e!==t&&(t[12]=e[12],t[13]=e[13],t[14]=e[14],t[15]=e[15]),t)}function ht(t,e){return t[0]=e[12],t[1]=e[13],t[2]=e[14],t}function he(t,e){let r=e[0],i=e[1],s=e[2],l=e[4],n=e[5],a=e[6],h=e[8],o=e[9],c=e[10];return t[0]=Math.hypot(r,i,s),t[1]=Math.hypot(l,n,a),t[2]=Math.hypot(h,o,c),t}function ot(t){let e=t[0],r=t[1],i=t[2],s=t[4],l=t[5],n=t[6],a=t[8],h=t[9],o=t[10],c=e*e+r*r+i*i,f=s*s+l*l+n*n,u=a*a+h*h+o*o;return Math.sqrt(Math.max(c,f,u))}var oe=(function(){let t=[1,1,1];return function(e,r){let i=t;he(i,r);let s=1/i[0],l=1/i[1],n=1/i[2],a=r[0]*s,h=r[1]*l,o=r[2]*n,c=r[4]*s,f=r[5]*l,u=r[6]*n,d=r[8]*s,p=r[9]*l,g=r[10]*n,x=a+f+g,m=0;return x>0?(m=Math.sqrt(x+1)*2,e[3]=.25*m,e[0]=(u-p)/m,e[1]=(d-o)/m,e[2]=(h-c)/m):a>f&&a>g?(m=Math.sqrt(1+a-f-g)*2,e[3]=(u-p)/m,e[0]=.25*m,e[1]=(h+c)/m,e[2]=(d+o)/m):f>g?(m=Math.sqrt(1+f-a-g)*2,e[3]=(d-o)/m,e[0]=(h+c)/m,e[1]=.25*m,e[2]=(u+p)/m):(m=Math.sqrt(1+g-a-f)*2,e[3]=(h-c)/m,e[0]=(d+o)/m,e[1]=(u+p)/m,e[2]=.25*m),e}})();function ct(t,e,r,i){let s=k([t[0],t[1],t[2]]),l=k([t[4],t[5],t[6]]),n=k([t[8],t[9],t[10]]);le(t)<0&&(s=-s),r[0]=t[12],r[1]=t[13],r[2]=t[14];let h=t.slice(),o=1/s,c=1/l,f=1/n;h[0]*=o,h[1]*=o,h[2]*=o,h[4]*=c,h[5]*=c,h[6]*=c,h[8]*=f,h[9]*=f,h[10]*=f,oe(e,h),i[0]=s,i[1]=l,i[2]=n}function ft(t,e,r,i){let s=t,l=e[0],n=e[1],a=e[2],h=e[3],o=l+l,c=n+n,f=a+a,u=l*o,d=l*c,p=l*f,g=n*c,x=n*f,m=a*f,E=h*o,M=h*c,_=h*f,F=i[0],v=i[1],C=i[2];return s[0]=(1-(g+m))*F,s[1]=(d+_)*F,s[2]=(p-M)*F,s[3]=0,s[4]=(d-_)*v,s[5]=(1-(u+m))*v,s[6]=(x+E)*v,s[7]=0,s[8]=(p+M)*C,s[9]=(x-E)*C,s[10]=(1-(u+g))*C,s[11]=0,s[12]=r[0],s[13]=r[1],s[14]=r[2],s[15]=1,s}function dt(t,e){let r=e[0],i=e[1],s=e[2],l=e[3],n=r+r,a=i+i,h=s+s,o=r*n,c=i*n,f=i*a,u=s*n,d=s*a,p=s*h,g=l*n,x=l*a,m=l*h;return t[0]=1-f-p,t[1]=c+m,t[2]=u-x,t[3]=0,t[4]=c-m,t[5]=1-o-p,t[6]=d+g,t[7]=0,t[8]=u+x,t[9]=d-g,t[10]=1-o-f,t[11]=0,t[12]=0,t[13]=0,t[14]=0,t[15]=1,t}function ut(t,e,r,i,s){let l=1/Math.tan(e/2),n=1/(i-s);return t[0]=l/r,t[1]=0,t[2]=0,t[3]=0,t[4]=0,t[5]=l,t[6]=0,t[7]=0,t[8]=0,t[9]=0,t[10]=(s+i)*n,t[11]=-1,t[12]=0,t[13]=0,t[14]=2*s*i*n,t[15]=0,t}function pt(t,e,r,i,s,l,n){let a=1/(e-r),h=1/(i-s),o=1/(l-n);return t[0]=-2*a,t[1]=0,t[2]=0,t[3]=0,t[4]=0,t[5]=-2*h,t[6]=0,t[7]=0,t[8]=0,t[9]=0,t[10]=2*o,t[11]=0,t[12]=(e+r)*a,t[13]=(s+i)*h,t[14]=(n+l)*o,t[15]=1,t}function gt(t,e,r,i){let s=e[0],l=e[1],n=e[2],a=i[0],h=i[1],o=i[2],c=s-r[0],f=l-r[1],u=n-r[2],d=c*c+f*f+u*u;d===0?u=1:(d=1/Math.sqrt(d),c*=d,f*=d,u*=d);let p=h*u-o*f,g=o*c-a*u,x=a*f-h*c;return d=p*p+g*g+x*x,d===0&&(o?a+=1e-6:h?o+=1e-6:h+=1e-6,p=h*u-o*f,g=o*c-a*u,x=a*f-h*c,d=p*p+g*g+x*x),d=1/Math.sqrt(d),p*=d,g*=d,x*=d,t[0]=p,t[1]=g,t[2]=x,t[3]=0,t[4]=f*x-u*g,t[5]=u*p-c*x,t[6]=c*g-f*p,t[7]=0,t[8]=c,t[9]=f,t[10]=u,t[11]=0,t[12]=s,t[13]=l,t[14]=n,t[15]=1,t}function ce(t,e,r){return t[0]=e[0]+r[0],t[1]=e[1]+r[1],t[2]=e[2]+r[2],t[3]=e[3]+r[3],t[4]=e[4]+r[4],t[5]=e[5]+r[5],t[6]=e[6]+r[6],t[7]=e[7]+r[7],t[8]=e[8]+r[8],t[9]=e[9]+r[9],t[10]=e[10]+r[10],t[11]=e[11]+r[11],t[12]=e[12]+r[12],t[13]=e[13]+r[13],t[14]=e[14]+r[14],t[15]=e[15]+r[15],t}function fe(t,e,r){return t[0]=e[0]-r[0],t[1]=e[1]-r[1],t[2]=e[2]-r[2],t[3]=e[3]-r[3],t[4]=e[4]-r[4],t[5]=e[5]-r[5],t[6]=e[6]-r[6],t[7]=e[7]-r[7],t[8]=e[8]-r[8],t[9]=e[9]-r[9],t[10]=e[10]-r[10],t[11]=e[11]-r[11],t[12]=e[12]-r[12],t[13]=e[13]-r[13],t[14]=e[14]-r[14],t[15]=e[15]-r[15],t}function xt(t,e,r){return t[0]=e[0]*r,t[1]=e[1]*r,t[2]=e[2]*r,t[3]=e[3]*r,t[4]=e[4]*r,t[5]=e[5]*r,t[6]=e[6]*r,t[7]=e[7]*r,t[8]=e[8]*r,t[9]=e[9]*r,t[10]=e[10]*r,t[11]=e[11]*r,t[12]=e[12]*r,t[13]=e[13]*r,t[14]=e[14]*r,t[15]=e[15]*r,t}var I=class extends Array{constructor(e=1,r=0,i=0,s=0,l=0,n=1,a=0,h=0,o=0,c=0,f=1,u=0,d=0,p=0,g=0,x=1){return super(e,r,i,s,l,n,a,h,o,c,f,u,d,p,g,x),this}get x(){return this[12]}get y(){return this[13]}get z(){return this[14]}get w(){return this[15]}set x(e){this[12]=e}set y(e){this[13]=e}set z(e){this[14]=e}set w(e){this[15]=e}set(e,r,i,s,l,n,a,h,o,c,f,u,d,p,g,x){return e.length?this.copy(e):(rt(this,e,r,i,s,l,n,a,h,o,c,f,u,d,p,g,x),this)}translate(e,r=this){return nt(this,r,e),this}rotate(e,r,i=this){return at(this,i,e,r),this}scale(e,r=this){return lt(this,r,typeof e=="number"?[e,e,e]:e),this}add(e,r){return r?ce(this,e,r):ce(this,this,e),this}sub(e,r){return r?fe(this,e,r):fe(this,this,e),this}multiply(e,r){return e.length?r?ae(this,e,r):ae(this,this,e):xt(this,this,e),this}identity(){return it(this),this}copy(e){return tt(this,e),this}fromPerspective({fov:e,aspect:r,near:i,far:s}={}){return ut(this,e,r,i,s),this}fromOrthogonal({left:e,right:r,bottom:i,top:s,near:l,far:n}){return pt(this,e,r,i,s,l,n),this}fromQuaternion(e){return dt(this,e),this}setPosition(e){return this.x=e[0],this.y=e[1],this.z=e[2],this}inverse(e=this){return st(this,e),this}compose(e,r,i){return ft(this,e,r,i),this}decompose(e,r,i){return ct(this,e,r,i),this}getRotation(e){return oe(e,this),this}getTranslation(e){return ht(e,this),this}getScaling(e){return he(e,this),this}getMaxScaleOnAxis(){return ot(this)}lookAt(e,r,i){return gt(this,e,r,i),this}determinant(){return le(this)}fromArray(e,r=0){return this[0]=e[r],this[1]=e[r+1],this[2]=e[r+2],this[3]=e[r+3],this[4]=e[r+4],this[5]=e[r+5],this[6]=e[r+6],this[7]=e[r+7],this[8]=e[r+8],this[9]=e[r+9],this[10]=e[r+10],this[11]=e[r+11],this[12]=e[r+12],this[13]=e[r+13],this[14]=e[r+14],this[15]=e[r+15],this}toArray(e=[],r=0){return e[r]=this[0],e[r+1]=this[1],e[r+2]=this[2],e[r+3]=this[3],e[r+4]=this[4],e[r+5]=this[5],e[r+6]=this[6],e[r+7]=this[7],e[r+8]=this[8],e[r+9]=this[9],e[r+10]=this[10],e[r+11]=this[11],e[r+12]=this[12],e[r+13]=this[13],e[r+14]=this[14],e[r+15]=this[15],e}};function mt(t,e,r="YXZ"){return r==="XYZ"?(t[1]=Math.asin(Math.min(Math.max(e[8],-1),1)),Math.abs(e[8])<.99999?(t[0]=Math.atan2(-e[9],e[10]),t[2]=Math.atan2(-e[4],e[0])):(t[0]=Math.atan2(e[6],e[5]),t[2]=0)):r==="YXZ"?(t[0]=Math.asin(-Math.min(Math.max(e[9],-1),1)),Math.abs(e[9])<.99999?(t[1]=Math.atan2(e[8],e[10]),t[2]=Math.atan2(e[1],e[5])):(t[1]=Math.atan2(-e[2],e[0]),t[2]=0)):r==="ZXY"?(t[0]=Math.asin(Math.min(Math.max(e[6],-1),1)),Math.abs(e[6])<.99999?(t[1]=Math.atan2(-e[2],e[10]),t[2]=Math.atan2(-e[4],e[5])):(t[1]=0,t[2]=Math.atan2(e[1],e[0]))):r==="ZYX"?(t[1]=Math.asin(-Math.min(Math.max(e[2],-1),1)),Math.abs(e[2])<.99999?(t[0]=Math.atan2(e[6],e[10]),t[2]=Math.atan2(e[1],e[0])):(t[0]=0,t[2]=Math.atan2(-e[4],e[5]))):r==="YZX"?(t[2]=Math.asin(Math.min(Math.max(e[1],-1),1)),Math.abs(e[1])<.99999?(t[0]=Math.atan2(-e[9],e[5]),t[1]=Math.atan2(-e[2],e[0])):(t[0]=0,t[1]=Math.atan2(e[8],e[10]))):r==="XZY"&&(t[2]=Math.asin(-Math.min(Math.max(e[4],-1),1)),Math.abs(e[4])<.99999?(t[0]=Math.atan2(e[6],e[5]),t[1]=Math.atan2(e[8],e[0])):(t[0]=Math.atan2(-e[9],e[10]),t[1]=0)),t}var yt=new I,Y=class extends Array{constructor(e=0,r=e,i=e,s="YXZ"){super(e,r,i),this.order=s,this.onChange=()=>{},this._target=this;let l=["0","1","2"];return new Proxy(this,{set(n,a){let h=Reflect.set(...arguments);return h&&l.includes(a)&&n.onChange(),h}})}get x(){return this[0]}get y(){return this[1]}get z(){return this[2]}set x(e){this._target[0]=e,this.onChange()}set y(e){this._target[1]=e,this.onChange()}set z(e){this._target[2]=e,this.onChange()}set(e,r=e,i=e){return e.length?this.copy(e):(this._target[0]=e,this._target[1]=r,this._target[2]=i,this.onChange(),this)}copy(e){return this._target[0]=e[0],this._target[1]=e[1],this._target[2]=e[2],this.onChange(),this}reorder(e){return this._target.order=e,this.onChange(),this}fromRotationMatrix(e,r=this.order){return mt(this._target,e,r),this.onChange(),this}fromQuaternion(e,r=this.order,i){return yt.fromQuaternion(e),this._target.fromRotationMatrix(yt,r),i||this.onChange(),this}fromArray(e,r=0){return this._target[0]=e[r],this._target[1]=e[r+1],this._target[2]=e[r+2],this}toArray(e=[],r=0){return e[r]=this[0],e[r+1]=this[1],e[r+2]=this[2],e}};var Z=class{constructor(){this.parent=null,this.children=[],this.visible=!0,this.matrix=new I,this.worldMatrix=new I,this.matrixAutoUpdate=!0,this.worldMatrixNeedsUpdate=!1,this.position=new O,this.quaternion=new X,this.scale=new O(1),this.rotation=new Y,this.up=new O(0,1,0),this.rotation._target.onChange=()=>this.quaternion.fromEuler(this.rotation,!0),this.quaternion._target.onChange=()=>this.rotation.fromQuaternion(this.quaternion,void 0,!0)}setParent(e,r=!0){this.parent&&e!==this.parent&&this.parent.removeChild(this,!1),this.parent=e,r&&e&&e.addChild(this,!1)}addChild(e,r=!0){~this.children.indexOf(e)||this.children.push(e),r&&e.setParent(this,!1)}removeChild(e,r=!0){~this.children.indexOf(e)&&this.children.splice(this.children.indexOf(e),1),r&&e.setParent(null,!1)}updateMatrixWorld(e){this.matrixAutoUpdate&&this.updateMatrix(),(this.worldMatrixNeedsUpdate||e)&&(this.parent===null?this.worldMatrix.copy(this.matrix):this.worldMatrix.multiply(this.parent.worldMatrix,this.matrix),this.worldMatrixNeedsUpdate=!1,e=!0);for(let r=0,i=this.children.length;r<i;r++)this.children[r].updateMatrixWorld(e)}updateMatrix(){this.matrix.compose(this.quaternion,this.position,this.scale),this.worldMatrixNeedsUpdate=!0}traverse(e){if(!e(this))for(let r=0,i=this.children.length;r<i;r++)this.children[r].traverse(e)}decompose(){this.matrix.decompose(this.quaternion._target,this.position,this.scale),this.rotation.fromQuaternion(this.quaternion)}lookAt(e,r=!1){r?this.matrix.lookAt(this.position,e,this.up):this.matrix.lookAt(e,this.position,this.up),this.matrix.getRotation(this.quaternion._target),this.rotation.fromQuaternion(this.quaternion)}};function Mt(t,e){return t[0]=e[0],t[1]=e[1],t[2]=e[2],t[3]=e[4],t[4]=e[5],t[5]=e[6],t[6]=e[8],t[7]=e[9],t[8]=e[10],t}function _t(t,e){let r=e[0],i=e[1],s=e[2],l=e[3],n=r+r,a=i+i,h=s+s,o=r*n,c=i*n,f=i*a,u=s*n,d=s*a,p=s*h,g=l*n,x=l*a,m=l*h;return t[0]=1-f-p,t[3]=c-m,t[6]=u+x,t[1]=c+m,t[4]=1-o-p,t[7]=d-g,t[2]=u-x,t[5]=d+g,t[8]=1-o-f,t}function vt(t,e){return t[0]=e[0],t[1]=e[1],t[2]=e[2],t[3]=e[3],t[4]=e[4],t[5]=e[5],t[6]=e[6],t[7]=e[7],t[8]=e[8],t}function Ft(t,e,r,i,s,l,n,a,h,o){return t[0]=e,t[1]=r,t[2]=i,t[3]=s,t[4]=l,t[5]=n,t[6]=a,t[7]=h,t[8]=o,t}function wt(t){return t[0]=1,t[1]=0,t[2]=0,t[3]=0,t[4]=1,t[5]=0,t[6]=0,t[7]=0,t[8]=1,t}function Et(t,e){let r=e[0],i=e[1],s=e[2],l=e[3],n=e[4],a=e[5],h=e[6],o=e[7],c=e[8],f=c*n-a*o,u=-c*l+a*h,d=o*l-n*h,p=r*f+i*u+s*d;return p?(p=1/p,t[0]=f*p,t[1]=(-c*i+s*o)*p,t[2]=(a*i-s*n)*p,t[3]=u*p,t[4]=(c*r-s*h)*p,t[5]=(-a*r+s*l)*p,t[6]=d*p,t[7]=(-o*r+i*h)*p,t[8]=(n*r-i*l)*p,t):null}function de(t,e,r){let i=e[0],s=e[1],l=e[2],n=e[3],a=e[4],h=e[5],o=e[6],c=e[7],f=e[8],u=r[0],d=r[1],p=r[2],g=r[3],x=r[4],m=r[5],E=r[6],M=r[7],_=r[8];return t[0]=u*i+d*n+p*o,t[1]=u*s+d*a+p*c,t[2]=u*l+d*h+p*f,t[3]=g*i+x*n+m*o,t[4]=g*s+x*a+m*c,t[5]=g*l+x*h+m*f,t[6]=E*i+M*n+_*o,t[7]=E*s+M*a+_*c,t[8]=E*l+M*h+_*f,t}function Ct(t,e,r){let i=e[0],s=e[1],l=e[2],n=e[3],a=e[4],h=e[5],o=e[6],c=e[7],f=e[8],u=r[0],d=r[1];return t[0]=i,t[1]=s,t[2]=l,t[3]=n,t[4]=a,t[5]=h,t[6]=u*i+d*n+o,t[7]=u*s+d*a+c,t[8]=u*l+d*h+f,t}function bt(t,e,r){let i=e[0],s=e[1],l=e[2],n=e[3],a=e[4],h=e[5],o=e[6],c=e[7],f=e[8],u=Math.sin(r),d=Math.cos(r);return t[0]=d*i+u*n,t[1]=d*s+u*a,t[2]=d*l+u*h,t[3]=d*n-u*i,t[4]=d*a-u*s,t[5]=d*h-u*l,t[6]=o,t[7]=c,t[8]=f,t}function At(t,e,r){let i=r[0],s=r[1];return t[0]=i*e[0],t[1]=i*e[1],t[2]=i*e[2],t[3]=s*e[3],t[4]=s*e[4],t[5]=s*e[5],t[6]=e[6],t[7]=e[7],t[8]=e[8],t}function St(t,e){let r=e[0],i=e[1],s=e[2],l=e[3],n=e[4],a=e[5],h=e[6],o=e[7],c=e[8],f=e[9],u=e[10],d=e[11],p=e[12],g=e[13],x=e[14],m=e[15],E=r*a-i*n,M=r*h-s*n,_=r*o-l*n,F=i*h-s*a,v=i*o-l*a,C=s*o-l*h,L=c*g-f*p,S=c*x-u*p,b=c*m-d*p,z=f*x-u*g,A=f*m-d*g,T=u*m-d*x,w=E*T-M*A+_*z+F*b-v*S+C*L;return w?(w=1/w,t[0]=(a*T-h*A+o*z)*w,t[1]=(h*b-n*T-o*S)*w,t[2]=(n*A-a*b+o*L)*w,t[3]=(s*A-i*T-l*z)*w,t[4]=(r*T-s*b+l*S)*w,t[5]=(i*b-r*A-l*L)*w,t[6]=(g*C-x*v+m*F)*w,t[7]=(x*_-p*C-m*M)*w,t[8]=(p*v-g*_+m*E)*w,t):null}var H=class extends Array{constructor(e=1,r=0,i=0,s=0,l=1,n=0,a=0,h=0,o=1){return super(e,r,i,s,l,n,a,h,o),this}set(e,r,i,s,l,n,a,h,o){return e.length?this.copy(e):(Ft(this,e,r,i,s,l,n,a,h,o),this)}translate(e,r=this){return Ct(this,r,e),this}rotate(e,r=this){return bt(this,r,e),this}scale(e,r=this){return At(this,r,e),this}multiply(e,r){return r?de(this,e,r):de(this,this,e),this}identity(){return wt(this),this}copy(e){return vt(this,e),this}fromMatrix4(e){return Mt(this,e),this}fromQuaternion(e){return _t(this,e),this}fromBasis(e,r,i){return this.set(e[0],e[1],e[2],r[0],r[1],r[2],i[0],i[1],i[2]),this}inverse(e=this){return Et(this,e),this}getNormalMatrix(e){return St(this,e),this}};var $t=0,N=class extends Z{constructor(e,{geometry:r,program:i,mode:s=e.TRIANGLES,frustumCulled:l=!0,renderOrder:n=0}={}){super(),e.canvas||console.error("gl not passed as first argument to Mesh"),this.gl=e,this.id=$t++,this.geometry=r,this.program=i,this.mode=s,this.frustumCulled=l,this.renderOrder=n,this.modelViewMatrix=new I,this.normalMatrix=new H,this.beforeRenderCallbacks=[],this.afterRenderCallbacks=[]}onBeforeRender(e){return this.beforeRenderCallbacks.push(e),this}onAfterRender(e){return this.afterRenderCallbacks.push(e),this}draw({camera:e}={}){e&&(this.program.uniforms.modelMatrix||Object.assign(this.program.uniforms,{modelMatrix:{value:null},viewMatrix:{value:null},modelViewMatrix:{value:null},normalMatrix:{value:null},projectionMatrix:{value:null},cameraPosition:{value:null}}),this.program.uniforms.projectionMatrix.value=e.projectionMatrix,this.program.uniforms.cameraPosition.value=e.worldPosition,this.program.uniforms.viewMatrix.value=e.viewMatrix,this.modelViewMatrix.multiply(e.viewMatrix,this.worldMatrix),this.normalMatrix.getNormalMatrix(this.modelViewMatrix),this.program.uniforms.modelMatrix.value=this.worldMatrix,this.program.uniforms.modelViewMatrix.value=this.modelViewMatrix,this.program.uniforms.normalMatrix.value=this.normalMatrix),this.beforeRenderCallbacks.forEach(i=>i&&i({mesh:this,camera:e}));let r=this.program.cullFace&&this.worldMatrix.determinant()<0;this.program.use({flipFaces:r}),this.geometry.draw({mode:this.mode,program:this.program}),this.afterRenderCallbacks.forEach(i=>i&&i({mesh:this,camera:e}))}};var q=class extends Q{constructor(e,{attributes:r={}}={}){Object.assign(r,{position:{size:2,data:new Float32Array([-1,-1,3,-1,-1,3])},uv:{size:2,data:new Float32Array([0,0,2,0,0,2])}}),super(e,r)}};var zt=`#version 300 es
in vec2 position;
void main() {
  gl_Position = vec4(position, 0.0, 1.0);
}
`,Tt=`#version 300 es
precision highp float;
uniform vec2 iResolution;
uniform float iTime;
uniform float uSpeed;
uniform float uScale;
uniform float uDetail;
uniform float uGlow;
uniform float uCoreSize;
uniform float uSwirl;
uniform float uFold;
uniform float uBlackPoint;
uniform float uBrightness;
uniform float uColorMode;
uniform float uGrain;
uniform float uGrainIntensity;
uniform float uOpacity;
uniform vec2 uMouse;
uniform float uMouseStrength;
uniform bool uEnableMouse;
uniform vec3 uColor1;
uniform vec3 uColor2;
uniform vec3 uColor3;
uniform vec3 uBackgroundColor;
uniform bool uLightMode;
out vec4 fragColor;

float hash(vec2 p) {
  return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453);
}

void main() {
  float time = iTime * uSpeed;
  vec2 p = uScale * ((gl_FragCoord.xy - 0.5 * iResolution.xy) / iResolution.y) - 0.5;

  vec2 drift = vec2(0.0);
  if (uEnableMouse) {
    drift = (uMouse - 0.5) * uMouseStrength * 2.0;
  }
  p += drift;

  vec2 i = p;
  float c = 0.0;
  float r = length(p + vec2(sin(time), sin(time * 0.3 + 5.0)) * 0.5);
  float d = length(p);
  float rot = d + time + p.x * uSwirl;

  float cosRot = cos(rot);
  mat2 warp = mat2(cos(rot - sin(time / 5.0)), sin(rot), -sin(cosRot - time), cosRot) * uFold;
  float glowCore = uGlow * uCoreSize;

  for (float n = 0.0; n < 8.0; n++) {
    if (n >= uDetail) break;
    p *= warp;
    float t = r - time / (n + 3.0);
    i -= p + vec2(cos(t - i.x - r) + sin(t + i.y), sin(t - i.y) + cos(t + i.x) + r);
    c += glowCore / length(vec2(sin(i.x + t), cos(i.y + t)));
  }

  c /= 6.0;

  float intensity = max(c - uBlackPoint, 0.0) * uBrightness;

  float g = clamp(intensity, 0.0, 1.0);

  float mid = 0.5;
  if (uColorMode > 1.5) {
    mid = 0.65;
  } else if (uColorMode > 0.5) {
    mid = 0.35;
  }

  vec3 col = mix(uColor1, uColor2, smoothstep(0.0, mid, g));
  col = mix(col, uColor3, smoothstep(mid, 1.0, g));

  float a = g;
  if (uGrain > 0.5) {
    float gr = hash(gl_FragCoord.xy + iTime);
    a += (gr - 0.5) * uGrainIntensity;
  }
  a = clamp(a, 0.0, 1.0) * uOpacity;
  if (uLightMode) {
    float signal = 1.0 - exp(-max(c, 0.0) * 6.5);
    float body = smoothstep(0.075, 0.68, signal);
    float ridge = smoothstep(0.42, 0.92, signal);

    vec3 lightCol = mix(uColor1, uColor2, smoothstep(0.08, 0.52, signal));
    lightCol = mix(lightCol, uColor3, smoothstep(0.52, 0.96, signal));
    lightCol = mix(lightCol, lightCol * 0.72, ridge * 0.24);

    float coverage = body * mix(0.2, 0.86, signal) * uOpacity;
    if (uGrain > 0.5) {
      float gr = hash(gl_FragCoord.xy + iTime);
      coverage += (gr - 0.5) * uGrainIntensity * body * 0.16;
    }
    fragColor = vec4(mix(uBackgroundColor, lightCol, clamp(coverage, 0.0, 0.92)), 1.0);
  } else {
    fragColor = vec4(col * a, a);
  }
}
`,Lt=`
attribute vec2 uv;
attribute vec2 position;
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position, 0, 1);
}
`,Rt=`
precision highp float;

uniform float uTime;
uniform vec3 uResolution;
uniform float uSpeed;
uniform float uInnerLines;
uniform float uOuterLines;
uniform float uWarpIntensity;
uniform float uRotation;
uniform float uEdgeFadeWidth;
uniform float uColorCycleSpeed;
uniform float uBrightness;
uniform vec3 uColor1;
uniform vec3 uColor2;
uniform vec3 uColor3;
uniform vec2 uMouse;
uniform float uMouseInfluence;
uniform bool uEnableMouse;
uniform float uLightMode;

#define HALF_PI 1.5707963

float hashF(float n) {
  return fract(sin(n * 127.1) * 43758.5453123);
}

float smoothNoise(float x) {
  float i = floor(x);
  float f = fract(x);
  float u = f * f * (3.0 - 2.0 * f);
  return mix(hashF(i), hashF(i + 1.0), u);
}

float displaceA(float coord, float t) {
  float result = sin(coord * 2.123) * 0.2;
  result += sin(coord * 3.234 + t * 4.345) * 0.1;
  result += sin(coord * 0.589 + t * 0.934) * 0.5;
  return result;
}

float displaceB(float coord, float t) {
  float result = sin(coord * 1.345) * 0.3;
  result += sin(coord * 2.734 + t * 3.345) * 0.2;
  result += sin(coord * 0.189 + t * 0.934) * 0.3;
  return result;
}

vec2 rotate2D(vec2 p, float angle) {
  float c = cos(angle);
  float s = sin(angle);
  return vec2(p.x * c - p.y * s, p.x * s + p.y * c);
}

void main() {
  vec2 coords = gl_FragCoord.xy / uResolution.xy;
  coords = coords * 2.0 - 1.0;
  coords = rotate2D(coords, uRotation);

  float halfT = uTime * uSpeed * 0.5;
  float fullT = uTime * uSpeed;

  float mouseWarp = 0.0;
  if (uEnableMouse) {
    vec2 mPos = rotate2D(uMouse * 2.0 - 1.0, uRotation);
    float mDist = length(coords - mPos);
    mouseWarp = uMouseInfluence * exp(-mDist * mDist * 4.0);
  }

  float warpAx = coords.x + displaceA(coords.y, halfT) * uWarpIntensity + mouseWarp;
  float warpAy = coords.y - displaceA(coords.x * cos(fullT) * 1.235, halfT) * uWarpIntensity;
  float warpBx = coords.x + displaceB(coords.y, halfT) * uWarpIntensity + mouseWarp;
  float warpBy = coords.y - displaceB(coords.x * sin(fullT) * 1.235, halfT) * uWarpIntensity;

  vec2 fieldA = vec2(warpAx, warpAy);
  vec2 fieldB = vec2(warpBx, warpBy);
  vec2 blended = mix(fieldA, fieldB, clamp(mix(fieldA, fieldB, 0.5), 0.0, 1.0));

  float fadeTop = smoothstep(uEdgeFadeWidth, uEdgeFadeWidth + 0.4, blended.y);
  float fadeBottom = 1.0 - smoothstep(-(uEdgeFadeWidth + 0.4), -uEdgeFadeWidth, blended.y);
  float vMask = 1.0 - max(fadeTop, fadeBottom);

  float tileCount = mix(uOuterLines, uInnerLines, vMask);
  float scaledY = blended.y * tileCount;
  float nY = smoothNoise(abs(scaledY));

  float ridge = pow(
    step(abs(nY - blended.x) * 2.0, HALF_PI) * cos(2.0 * (nY - blended.x)),
    5.0
  );

  float lines = 0.0;
  for (float i = 1.0; i < 3.0; i += 1.0) {
    lines += pow(max(fract(scaledY), fract(-scaledY)), i * 2.0);
  }

  float pattern = vMask * lines;

  float cycleT = fullT * uColorCycleSpeed;
  float rChannel = (pattern + lines * ridge) * (cos(blended.y + cycleT * 0.234) * 0.5 + 1.0);
  float gChannel = (pattern + vMask * ridge) * (sin(blended.x + cycleT * 1.745) * 0.5 + 1.0);
  float bChannel = (pattern + lines * ridge) * (cos(blended.x + cycleT * 0.534) * 0.5 + 1.0);

  vec3 col = (rChannel * uColor1 + gChannel * uColor2 + bChannel * uColor3) * uBrightness;
  float alpha = clamp(length(col), 0.0, 1.0);

  if (uLightMode > 0.5) {
    vec3 weights = pow(max(vec3(rChannel, gChannel, bChannel), vec3(0.0)), vec3(3.0));
    float weightSum = max(weights.r + weights.g + weights.b, 0.0001);
    vec3 chroma = (weights.r * uColor1 + weights.g * uColor2 + weights.b * uColor3) / weightSum;
    float neutral = min(chroma.r, min(chroma.g, chroma.b));
    chroma = max(chroma - vec3(neutral * 0.92), vec3(0.0));
    float peak = max(chroma.r, max(chroma.g, chroma.b));
    chroma = pow(clamp(chroma / max(peak, 0.0001), 0.0, 1.0), vec3(1.08));
    float ink = clamp(max(rChannel, max(gChannel, bChannel)) * uBrightness * 1.15, 0.0, 0.92);
    gl_FragColor = vec4(mix(vec3(1.0), chroma, ink), 1.0);
  } else {
    gl_FragColor = vec4(col, alpha);
  }
}
`,Ot=`
attribute vec2 position;
void main() {
  gl_Position = vec4(position, 0.0, 1.0);
}
`,Bt=`
precision highp float;

uniform vec2 u_res;
uniform float u_time;
uniform vec2 u_mouse;
uniform float u_isDark;
uniform float u_speed;
uniform float u_turbulence;
uniform float u_mouseInfluence;
uniform float u_grain;
uniform float u_sparkle;
uniform float u_vignette;
uniform float u_opacity;

uniform vec3 u_darkA;
uniform vec3 u_darkB;
uniform vec3 u_darkC;
uniform vec3 u_lightA;
uniform vec3 u_lightB;
uniform vec3 u_lightC;

vec3 mod289(vec3 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec2 mod289(vec2 x) { return x - floor(x * (1.0 / 289.0)) * 289.0; }
vec3 permute(vec3 x) { return mod289(((x * 34.0) + 1.0) * x); }

float snoise(vec2 v) {
  const vec4 C = vec4(0.211324865405187, 0.366025403784439,
                     -0.577350269189626, 0.024390243902439);
  vec2 i = floor(v + dot(v, C.yy));
  vec2 x0 = v - i + dot(i, C.xx);
  vec2 i1 = (x0.x > x0.y) ? vec2(1.0, 0.0) : vec2(0.0, 1.0);
  vec4 x12 = x0.xyxy + C.xxzz;
  x12.xy -= i1;
  i = mod289(i);
  vec3 p = permute(permute(i.y + vec3(0.0, i1.y, 1.0)) + i.x + vec3(0.0, i1.x, 1.0));
  vec3 m = max(0.5 - vec3(dot(x0, x0), dot(x12.xy, x12.xy), dot(x12.zw, x12.zw)), 0.0);
  m = m * m;
  m = m * m;
  vec3 x = 2.0 * fract(p * C.www) - 1.0;
  vec3 h = abs(x) - 0.5;
  vec3 ox = floor(x + 0.5);
  vec3 a0 = x - ox;
  m *= 1.79284291400159 - 0.85373472095314 * (a0 * a0 + h * h);
  vec3 g;
  g.x = a0.x * x0.x + h.x * x0.y;
  g.yz = a0.yz * x12.xz + h.yz * x12.yw;
  return 130.0 * dot(m, g);
}

float fbm(vec2 p, float turbulence) {
  float total = 0.0;
  float amp = 0.5;
  float freq = 1.0;
  mat2 rot = mat2(cos(0.45), sin(0.45), -sin(0.45), cos(0.45));
  for (int i = 0; i < 5; i++) {
    total += snoise(p * freq) * amp;
    p = rot * p;
    freq *= mix(1.85, 2.35, clamp(turbulence, 0.0, 2.0) * 0.5);
    amp *= 0.5;
  }
  return total;
}

void main() {
  vec2 uv = gl_FragCoord.xy / u_res;
  float aspect = u_res.x / max(u_res.y, 1.0);
  vec2 p = (uv - 0.5) * vec2(aspect, 1.0);
  float t = u_time * (0.15 * u_speed);

  vec2 mouse = (u_mouse - 0.5) * vec2(aspect, 1.0);
  float dMouse = length(p - mouse);
  p += (mouse - p) * 0.02 * u_mouseInfluence * (1.0 - smoothstep(0.0, 0.45, dMouse));

  vec2 flow = vec2(
    fbm(p + vec2(t * 0.2, t * 0.1), u_turbulence),
    fbm(p + vec2(-t * 0.1, t * 0.3), u_turbulence)
  );

  float n = fbm(p * 2.0 + flow * 1.45, u_turbulence);
  float ridges = 1.0 - abs(snoise(p * 4.0 + n) * 2.0);
  ridges = pow(max(ridges, 0.0), 3.0);

  vec3 colorA = mix(u_lightA, u_darkA, u_isDark);
  vec3 colorB = mix(u_lightB, u_darkB, u_isDark);
  vec3 colorC = mix(u_lightC, u_darkC, u_isDark);

  vec3 col = mix(colorA, colorB, smoothstep(-0.5, 0.5, n));
  col = mix(col, colorC, smoothstep(0.25, 1.0, n * 0.52 + ridges * 0.48));

  float sparkle = pow(max(0.0, snoise(gl_FragCoord.xy * 0.2 + t * 2.0)), 18.0) * 0.5 * u_sparkle;
  vec3 sparkleColor = mix(vec3(0.56, 0.58, 0.72), vec3(0.8, 0.9, 1.0), u_isDark);
  col += sparkleColor * sparkle;

  float vigDark = 1.0 - smoothstep(0.5, mix(1.8, 1.55, u_isDark), length(p));
  col = mix(col, col * vigDark, u_isDark * u_vignette);
  float vigLight = 1.0 - smoothstep(0.4, 1.45, length(p));
  col = mix(mix(vec3(1.0), col, vigLight), col, u_isDark);

  float grain = (fract(sin(dot(gl_FragCoord.xy + t * 50.0, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) * (0.06 * u_grain);
  col += grain;

  gl_FragColor = vec4(clamp(col, 0.0, 1.0), u_opacity);
}
`;var It=6,Kt=1e3/30,Jt=1.25,Vt=new Map,V=new Map,kt=matchMedia("(prefers-reduced-motion: reduce)"),ue=document.getElementById("app"),y=t=>({value:t}),B=t=>[1,3,5].map(e=>parseInt(t.slice(e,e+2),16)/255);function er(t){let e=t.dataset.cabinetEffect,r=e==="molten",i=e==="plasma",s=document.createElement("canvas");s.setAttribute("aria-hidden","true");let l={alpha:!0,depth:!1,antialias:!1,powerPreference:"low-power",premultipliedAlpha:r},n,a,h,o,c=0,f=0,u=!1,d=!1,p=!1,g,x,m,E=Vt.get(e)||0,M=()=>{cancelAnimationFrame(c),c=0,f=0,t.dataset.effectRunning="false"},_=()=>{h?.remove(),a?.remove(),n?.getExtension("WEBGL_lose_context")?.loseContext()};function F(){p||(p=d=!0,M(),g?.disconnect(),x?.disconnect(),m&&s.removeEventListener("webglcontextlost",m),s.remove(),_())}let v=()=>{F(),t.dataset.effectState="fallback"};try{let S=function(){d||n.isContextLost()||((r?C.iTime:i?C.u_time:C.uTime).value=3.5+E,o.render({scene:L}),t.dataset.effectState="ready")},b=function(){return!d&&u&&!document.hidden&&!kt.matches&&E<It},z=function(R){if(c=0,!b()){M();return}f||(f=R);let ge=R-f;if(ge>=Kt){E=Math.min(It,E+Math.min(ge,100)/1e3),Vt.set(e,E),f=R;try{S()}catch{v();return}}b()?c=requestAnimationFrame(z):M()},A=function(){b()&&!c?(t.dataset.effectRunning="true",c=requestAnimationFrame(z)):b()||M()},T=function(){if(d)return;let R=t.getBoundingClientRect();o.setSize(Math.max(1,Math.round(R.width)),Math.max(1,Math.round(R.height))),(r?C.iResolution:i?C.u_res:C.uResolution).value=r||i?[n.drawingBufferWidth,n.drawingBufferHeight]:[n.drawingBufferWidth,n.drawingBufferHeight,n.drawingBufferWidth/n.drawingBufferHeight];try{S()}catch{v()}},w=function(){!d&&i&&(C.u_isDark.value=document.documentElement.dataset.theme==="dark"?1:0,S())};if(n=s.getContext(r?"webgl2":"webgl",l),!n)return t.dataset.effectState="fallback",{destroy(){},refresh(){}};o=new P({...l,canvas:s,webgl:r?2:1,dpr:Math.min(devicePixelRatio||1,Jt)}),n.clearColor(0,0,0,0),h=new q(n);let C=r?{iTime:y(0),iResolution:y([1,1]),uSpeed:y(.15),uScale:y(3),uDetail:y(3),uGlow:y(2.4),uCoreSize:y(.18),uSwirl:y(.8),uFold:y(-.2),uBlackPoint:y(.03),uBrightness:y(1.3),uColorMode:y(2),uGrain:y(0),uGrainIntensity:y(0),uOpacity:y(.8),uMouse:y([.5,.5]),uMouseStrength:y(0),uEnableMouse:y(!1),uColor1:y(B("#263896")),uColor2:y(B("#7c8cff")),uColor3:y(B("#b1c0ff")),uBackgroundColor:y(B("#3d48c8")),uLightMode:y(!1)}:i?{u_res:y([1,1]),u_time:y(0),u_mouse:y([.5,.5]),u_isDark:y(document.documentElement.dataset.theme==="dark"?1:0),u_speed:y(.55),u_turbulence:y(.8),u_mouseInfluence:y(0),u_grain:y(.2),u_sparkle:y(.35),u_vignette:y(.7),u_opacity:y(1),u_darkA:y(B("#101827")),u_darkB:y(B("#202d4a")),u_darkC:y(B("#354360")),u_lightA:y(B("#f2f4fb")),u_lightB:y(B("#e1e7f6")),u_lightC:y(B("#c3cff0"))}:{uTime:y(0),uResolution:y([1,1,1]),uSpeed:y(.18),uInnerLines:y(20),uOuterLines:y(26),uWarpIntensity:y(.65),uRotation:y(-Math.PI/4),uEdgeFadeWidth:y(.08),uColorCycleSpeed:y(.35),uBrightness:y(.12),uColor1:y(B("#6075ff")),uColor2:y(B("#94aaff")),uColor3:y(B("#dce7ff")),uMouse:y([.5,.5]),uMouseInfluence:y(0),uEnableMouse:y(!1),uLightMode:y(0)};if(a=new D(n,{vertex:r?zt:i?Ot:Lt,fragment:r?Tt:i?Bt:Rt,uniforms:C,depthTest:!1,depthWrite:!1,transparent:!0}),!n.getProgramParameter(a.program,n.LINK_STATUS))throw new Error("Shader linking failed");let L=new N(n,{geometry:h,program:a});return m=R=>{R.preventDefault(),v()},s.addEventListener("webglcontextlost",m),t.appendChild(s),g=new ResizeObserver(T),g.observe(t),T(),x=new IntersectionObserver(([R])=>{u=R.isIntersecting,A()}),x.observe(t),{refresh:A,theme:w,destroy:F}}catch{return v(),{destroy(){},refresh(){}}}}var pe=!1;function j(){if(pe)return;let t=[...ue.querySelectorAll("[data-cabinet-effect]")].filter(e=>!e.closest("[hidden]"));for(let[e,r]of V)t.includes(e)||(r.destroy(),V.delete(e));if(!navigator.connection?.saveData)for(let e of t)V.has(e)||V.set(e,er(e))}if(ue){new MutationObserver(j).observe(ue,{childList:!0,subtree:!0,attributes:!0,attributeFilter:["hidden"]});let t=()=>{document.hidden||j();for(let e of V.values())e.refresh()};document.addEventListener("visibilitychange",t),kt.addEventListener("change",t),new MutationObserver(()=>{for(let e of V.values())e.theme?.()}).observe(document.documentElement,{attributes:!0,attributeFilter:["data-theme"]}),window.addEventListener("pagehide",()=>{pe=!0;for(let e of V.values())e.destroy();V.clear()}),window.addEventListener("pageshow",()=>{pe=!1,j()}),j()}})();
